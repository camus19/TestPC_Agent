"""SSH and SCP execution wrappers for remote Linux PC communication."""

import subprocess
from dataclasses import dataclass

from nvme_mcp.config import get_host_config, get_ssh_key_path


@dataclass
class SSHResult:
    stdout: str
    stderr: str
    returncode: int
    ok: bool


def _build_ssh_options(key_path: str) -> list[str]:
    """Return common SSH/SCP options."""
    return [
        "-i", key_path,
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=10",
    ]


def ssh_exec(
    command: str,
    target: str | None = None,
    timeout: int = 30,
) -> SSHResult:
    """Execute a command on the remote Linux PC via SSH.

    Args:
        command: Shell command to run on the remote host.
        target: Host alias from hosts.json. Uses default if None.
        timeout: Seconds before the local subprocess is killed.

    Returns:
        SSHResult with stdout, stderr, returncode, and ok flag.
    """
    _, cfg = get_host_config(target)
    key_path = get_ssh_key_path()

    ssh_cmd = [
        "ssh",
        *_build_ssh_options(key_path),
        f"{cfg['user']}@{cfg['host']}",
        command,
    ]

    try:
        result = subprocess.run(
            ssh_cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return SSHResult(
            stdout=result.stdout,
            stderr=result.stderr,
            returncode=result.returncode,
            ok=result.returncode == 0,
        )
    except subprocess.TimeoutExpired:
        return SSHResult(
            stdout="",
            stderr=f"Command timed out after {timeout}s",
            returncode=-1,
            ok=False,
        )
    except FileNotFoundError:
        return SSHResult(
            stdout="",
            stderr="ssh command not found. Is OpenSSH installed?",
            returncode=-1,
            ok=False,
        )


def scp_download(
    remote_path: str,
    local_path: str,
    target: str | None = None,
    timeout: int = 60,
) -> SSHResult:
    """Download a file from the remote Linux PC via SCP.

    Args:
        remote_path: Absolute path on the remote host.
        local_path: Local destination path.
        target: Host alias from hosts.json. Uses default if None.
        timeout: Seconds before the local subprocess is killed.

    Returns:
        SSHResult with ok=True on success.
    """
    _, cfg = get_host_config(target)
    key_path = get_ssh_key_path()

    scp_cmd = [
        "scp",
        *_build_ssh_options(key_path),
        f"{cfg['user']}@{cfg['host']}:{remote_path}",
        local_path,
    ]

    try:
        result = subprocess.run(
            scp_cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return SSHResult(
            stdout=result.stdout,
            stderr=result.stderr,
            returncode=result.returncode,
            ok=result.returncode == 0,
        )
    except subprocess.TimeoutExpired:
        return SSHResult(
            stdout="",
            stderr=f"SCP timed out after {timeout}s",
            returncode=-1,
            ok=False,
        )
    except FileNotFoundError:
        return SSHResult(
            stdout="",
            stderr="scp command not found. Is OpenSSH installed?",
            returncode=-1,
            ok=False,
        )


def scp_upload(
    local_path: str,
    remote_path: str,
    target: str | None = None,
    timeout: int = 60,
) -> SSHResult:
    """Upload a file from the local machine to the remote Linux PC via SCP.

    Args:
        local_path: Local source file path.
        remote_path: Absolute destination path on the remote host.
        target: Host alias from hosts.json. Uses default if None.
        timeout: Seconds before the local subprocess is killed.

    Returns:
        SSHResult with ok=True on success.
    """
    _, cfg = get_host_config(target)
    key_path = get_ssh_key_path()

    scp_cmd = [
        "scp",
        *_build_ssh_options(key_path),
        local_path,
        f"{cfg['user']}@{cfg['host']}:{remote_path}",
    ]

    try:
        result = subprocess.run(
            scp_cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return SSHResult(
            stdout=result.stdout,
            stderr=result.stderr,
            returncode=result.returncode,
            ok=result.returncode == 0,
        )
    except subprocess.TimeoutExpired:
        return SSHResult(
            stdout="",
            stderr=f"SCP upload timed out after {timeout}s",
            returncode=-1,
            ok=False,
        )
    except FileNotFoundError:
        return SSHResult(
            stdout="",
            stderr="scp command not found. Is OpenSSH installed?",
            returncode=-1,
            ok=False,
        )


def format_result(r: SSHResult) -> str:
    """Format SSH result into an LLM-friendly string."""
    out = r.stdout.strip()
    err = r.stderr.strip()
    if r.ok:
        return out if out else "(no output)"
    parts = []
    if err:
        parts.append(err)
    if out:
        parts.append(out)
    return f"[ERROR rc={r.returncode}]\n" + "\n".join(parts) if parts else f"[ERROR rc={r.returncode}]"
