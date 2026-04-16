"""Host configuration and SSH settings.

Reads host definitions from hosts.json (located next to the executable or project root).
Bridge UI can edit hosts.json directly; changes are picked up on next tool call.
"""

import json
import os
import sys
from pathlib import Path
from typing import TypedDict


class HostConfig(TypedDict):
    host: str
    user: str


def get_base_dir() -> Path:
    """Return base directory: exe location (PyInstaller) or project root (dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent.parent


SSH_KEY_PATH: str = os.environ.get("NVME_MCP_SSH_KEY", "~/.ssh/id_nvme")

HOSTS_FILE_PATH: str = os.environ.get(
    "NVME_MCP_HOSTS_FILE",
    str(get_base_dir() / "hosts.json"),
)

DOWNLOAD_DIR: str = os.environ.get(
    "NVME_MCP_DOWNLOAD_DIR",
    str(Path.home() / "nvme_mcp_downloads"),
)


def get_ssh_key_path() -> str:
    """Return expanded SSH private key path."""
    return str(Path(SSH_KEY_PATH).expanduser())


def load_hosts() -> dict:
    """Load hosts.json and return its contents.

    Re-reads the file on every call so Bridge UI edits take effect immediately.
    """
    path = Path(HOSTS_FILE_PATH)
    if not path.exists():
        raise FileNotFoundError(
            f"hosts.json not found at {path}. "
            "Copy hosts.json.example to hosts.json and configure your hosts."
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_host_config(target: str | None = None) -> tuple[str, HostConfig]:
    """Resolve target alias to host config.

    Args:
        target: Host alias (e.g. 'my-test-pc'). Uses default_host if None.

    Returns:
        Tuple of (resolved alias, HostConfig dict).
    """
    data = load_hosts()
    alias = target or data.get("default_host", "")
    hosts: dict[str, HostConfig] = data.get("hosts", {})

    if not alias:
        raise ValueError("No target specified and no default_host in hosts.json.")
    if alias not in hosts:
        available = ", ".join(hosts.keys()) or "(none)"
        raise ValueError(f"Unknown target '{alias}'. Available: {available}")

    return alias, hosts[alias]


def get_download_dir() -> Path:
    """Return download directory path, creating it if needed."""
    d = Path(DOWNLOAD_DIR).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d
