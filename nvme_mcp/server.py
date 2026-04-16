"""NVMe MCP Server — exposes NVMe and shell tools over MCP (stdio or HTTP)."""

import argparse
import json
import os
import re
import uuid

from fastmcp import FastMCP

from nvme_mcp.ssh_client import ssh_exec, scp_download, scp_upload, format_result
from nvme_mcp.config import get_download_dir

mcp = FastMCP("nvme-test-agent")


# ── Tool 1: Device listing ──────────────────────────────────────────────

@mcp.tool()
def nvme_list_devices(target: str | None = None) -> str:
    """List NVMe devices connected to the Linux Test PC.

    Run this first to discover device paths before calling nvme_exec.
    Returns device paths with model and serial info when available.

    Args:
        target: Host alias from hosts.json (e.g. 'my-test-pc'). Uses default if omitted.
    """
    # Try JSON output first
    r = ssh_exec("nvme list -o json", target=target)
    if r.ok and r.stdout.strip():
        try:
            data = json.loads(r.stdout)
            # Handle both "Devices" and "devices" key casing
            devices = data.get("Devices") or data.get("devices", [])
            if not devices:
                return "No NVMe devices found."
            lines = []
            for dev in devices:
                path = dev.get("DevicePath", dev.get("devicepath", "unknown"))
                model = dev.get("ModelNumber", dev.get("modelnumber", "")).strip()
                sn = dev.get("SerialNumber", dev.get("serialnumber", "")).strip()
                line = path
                if model:
                    line += f"  Model: {model}"
                if sn:
                    line += f"  SN: {sn}"
                lines.append(line)
            return "\n".join(lines)
        except (json.JSONDecodeError, KeyError, TypeError):
            pass  # Fall through to plain text

    # Fallback: plain text parsing
    r_plain = ssh_exec("nvme list", target=target)
    if not r_plain.ok:
        return format_result(r_plain)

    devices = re.findall(r"(/dev/nvme\S+)", r_plain.stdout)
    if devices:
        return "\n".join(devices)
    return r_plain.stdout.strip() if r_plain.stdout.strip() else "No NVMe devices found."


# ── Tool 2: NVMe command execution ─────────────────────────────────────

@mcp.tool()
def nvme_exec(args: str, target: str | None = None, timeout: int = 30) -> str:
    """Execute an nvme-cli command on the Linux Test PC.

    The full command will be: nvme {args}
    Compose the subcommand and options yourself.

    Args:
        args: Arguments passed to nvme (e.g. 'id-ctrl /dev/nvme0', 'smart-log /dev/nvme0').
        target: Host alias from hosts.json. Uses default if omitted.
        timeout: Seconds to wait (default 30).

    Examples:
        args="id-ctrl /dev/nvme0"
        args="smart-log /dev/nvme0"
        args="error-log /dev/nvme0"
        args="fw-log /dev/nvme0"
        args="read /dev/nvme0 --start-block=0 --block-count=1 --data-size=512"
    """
    return format_result(ssh_exec(f"nvme {args}", target=target, timeout=timeout))


# ── Tool 3: Shell command execution ────────────────────────────────────

@mcp.tool()
def shell_exec(
    command: str,
    target: str | None = None,
    timeout: int = 30,
    background: bool = False,
) -> str:
    """Execute a shell command on the Linux Test PC via SSH.

    Use for non-nvme tasks: dmesg, lsblk, fio, custom scripts, etc.

    For long-running commands (e.g. fio benchmarks), set background=True.
    This wraps the command with nohup and returns immediately with a PID
    and output file path. Check status later with:
        shell_exec("kill -0 <PID> 2>/dev/null && echo running || echo done")
    Read results with:
        file_read("<output_file>")

    Args:
        command: Full shell command to execute.
        target: Host alias from hosts.json. Uses default if omitted.
        timeout: Seconds to wait for synchronous execution (default 30).
        background: If True, run with nohup and return PID + output file path.

    Examples:
        command="dmesg | grep -i nvme | tail -20"
        command="lsblk -d -o NAME,SIZE,MODEL"
        command="fio --name=randread --ioengine=libaio --rw=randread --bs=4k --size=1G --runtime=60 --output-format=json --output=/tmp/fio_result.json /dev/nvme0n1"
    """
    if not background:
        return format_result(ssh_exec(command, target=target, timeout=timeout))

    # Background execution: wrap with nohup, return PID + output file
    uid = uuid.uuid4().hex[:8]
    output_file = f"/tmp/nvme_mcp_{uid}.log"
    bg_command = f"nohup {command} > {output_file} 2>&1 & echo $!"

    r = ssh_exec(bg_command, target=target, timeout=10)
    if not r.ok:
        return format_result(r)

    pid = r.stdout.strip().splitlines()[-1].strip()
    return json.dumps({
        "pid": pid,
        "output_file": output_file,
        "check_status": f'shell_exec("kill -0 {pid} 2>/dev/null && echo running || echo done")',
        "read_output": f'file_read("{output_file}")',
    }, indent=2)


# ── Tool 4: Remote file read ───────────────────────────────────────────

@mcp.tool()
def file_read(
    path: str,
    target: str | None = None,
    offset: int = 0,
    limit: int = 200,
) -> str:
    """Read contents of a file on the Linux Test PC.

    Supports pagination for large files via offset/limit (line-based).
    For binary files, use shell_exec("xxd <file> | head -N") instead.

    Args:
        path: Absolute file path on the remote host.
        target: Host alias from hosts.json. Uses default if omitted.
        offset: Number of lines to skip from the beginning (default 0).
        limit: Maximum number of lines to return (default 200).
    """
    # Get total line count
    r_count = ssh_exec(f"wc -l < {path}", target=target)
    total = r_count.stdout.strip() if r_count.ok else "?"

    # Read the requested range
    start = offset + 1
    end = offset + limit
    r = ssh_exec(f"sed -n '{start},{end}p' {path}", target=target)
    if not r.ok:
        return format_result(r)

    content = r.stdout.rstrip()
    return f"[lines {start}-{end} of {total}]\n{content}"


# ── Tool 5: File transfer (SCP download) ───────────────────────────────

@mcp.tool()
def file_transfer(remote_path: str, target: str | None = None) -> str:
    """Download a file from the Linux Test PC to the local machine via SCP.

    Returns the local file path where the downloaded file is saved.

    Args:
        remote_path: Absolute file path on the remote host.
        target: Host alias from hosts.json. Uses default if omitted.
    """
    download_dir = get_download_dir()
    filename = os.path.basename(remote_path)
    local_path = str(download_dir / filename)

    r = scp_download(remote_path, local_path, target=target)
    if not r.ok:
        return format_result(r)

    return f"Downloaded to: {local_path}"


# ── Tool 6: File upload (SCP upload) ───────────────────────────────────

@mcp.tool()
def file_upload(local_path: str, remote_path: str, target: str | None = None) -> str:
    """Upload a file from the local machine to the Linux Test PC via SCP.

    Use this to transfer firmware binaries, test scripts, fio job files,
    or data files to the Linux PC before executing commands on them.

    Args:
        local_path: Local file path (e.g. 'C:/fw/build/fw_v2.3.bin').
        remote_path: Destination path on the remote host (e.g. '/tmp/fw.bin').
        target: Host alias from hosts.json. Uses default if omitted.

    Examples:
        file_upload("C:/fw/fw_v2.3.bin", "/tmp/fw.bin")
        file_upload("C:/scripts/test.sh", "/tmp/test.sh")
        file_upload("C:/fio_jobs/randread.fio", "/tmp/randread.fio")
    """
    if not os.path.isfile(local_path):
        return f"[ERROR] Local file not found: {local_path}"

    r = scp_upload(local_path, remote_path, target=target)
    if not r.ok:
        return format_result(r)

    size = os.path.getsize(local_path)
    return f"Uploaded {local_path} ({size} bytes) → {remote_path}"


# ── Prompts: workflow templates ────────────────────────────────────────

@mcp.prompt()
def fw_update() -> str:
    """SSD 펌웨어 업데이트 워크플로우 가이드."""
    return """\
SSD 펌웨어 업데이트 절차:

1. 장치 확인
   → nvme_list_devices()

2. 현재 FW 버전 확인
   → nvme_exec("id-ctrl /dev/nvmeX") 에서 Firmware Revision 확인

3. FW 바이너리 업로드 (Windows → Linux)
   → file_upload("C:/fw/build/fw.bin", "/tmp/fw.bin")

4. FW 다운로드 (SSD에 기록)
   → nvme_exec("fw-download /dev/nvmeX --fw=/tmp/fw.bin")

5. FW 활성화
   → nvme_exec("fw-activate /dev/nvmeX --action=1")
   (action: 0=즉시교체, 1=다음리셋시, 2=즉시교체+리셋)

6. 업데이트 확인
   → nvme_exec("id-ctrl /dev/nvmeX") 에서 새 FW 버전 확인
   → nvme_exec("fw-log /dev/nvmeX") 로 FW 슬롯 확인
"""


@mcp.prompt()
def fio_benchmark() -> str:
    """fio 성능 벤치마크 워크플로우 가이드."""
    return """\
fio 성능 벤치마크 절차:

1. 장치 확인
   → nvme_list_devices()

2. 벤치마크 실행 (백그라운드)
   → shell_exec("fio --name=test --ioengine=libaio --direct=1 \\
       --rw=randread --bs=4k --numjobs=4 --iodepth=32 \\
       --size=1G --runtime=60 --time_based \\
       --output-format=json --output=/tmp/fio_result.json \\
       /dev/nvme0n1", background=True)

3. 진행 상태 확인
   → shell_exec("kill -0 <PID> 2>/dev/null && echo running || echo done")

4. 결과 읽기
   → file_read("/tmp/fio_result.json")

5. 결과 다운로드 (선택)
   → file_transfer("/tmp/fio_result.json")

일반적인 fio 옵션:
  --rw: randread, randwrite, randrw, read, write
  --bs: 4k, 8k, 16k, 128k, 1m
  --iodepth: 1, 16, 32, 64, 128
  --numjobs: 1, 4, 8
"""


@mcp.prompt()
def health_check() -> str:
    """SSD 상태 점검 워크플로우 가이드."""
    return """\
SSD 상태 점검 절차:

1. 장치 확인
   → nvme_list_devices()

2. 컨트롤러 정보 (FW 버전, 모델 등)
   → nvme_exec("id-ctrl /dev/nvmeX")

3. SMART 로그 (온도, 수명, 에러 횟수)
   → nvme_exec("smart-log /dev/nvmeX")

4. 에러 로그
   → nvme_exec("error-log /dev/nvmeX")

5. FW 슬롯 정보
   → nvme_exec("fw-log /dev/nvmeX")

6. 커널 로그에서 NVMe 관련 메시지 확인
   → shell_exec("dmesg | grep -i nvme | tail -30")

7. 디스크 정보
   → shell_exec("lsblk -d -o NAME,SIZE,MODEL,SERIAL,STATE")
"""


# ── Entry point ─────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="NVMe MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8090,
        help="HTTP port (default: 8090)",
    )
    args = parser.parse_args()

    if args.transport == "http":
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
