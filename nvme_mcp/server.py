"""NVMe MCP Server — exposes NVMe and shell tools over MCP (stdio or HTTP)."""

import argparse
import json
import os
import re
import uuid

from fastmcp import FastMCP

from nvme_mcp.ssh_client import ssh_exec, scp_download, format_result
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
