# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for nvme-mcp sidecar executable.

Build command:
    pip install -e ".[dev]"
    pyinstaller build.spec

Output:
    dist/nvme-mcp.exe  (single file, console mode)

Deployment:
    Place hosts.json next to the exe. The server auto-detects its location
    via sys.frozen / sys.executable.
"""

a = Analysis(
    ["nvme_mcp/__main__.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        "nvme_mcp.config",
        "nvme_mcp.ssh_client",
        "nvme_mcp.server",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="nvme-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,  # Required for stdio MCP transport
)
