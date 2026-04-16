"""Tests for nvme_mcp.server module."""

import json
from unittest.mock import patch, MagicMock

import pytest

from nvme_mcp.ssh_client import SSHResult
from nvme_mcp.server import (
    nvme_list_devices,
    nvme_exec,
    shell_exec,
    file_read,
    file_transfer,
    file_upload,
)


def _ok(stdout: str = "", stderr: str = "") -> SSHResult:
    return SSHResult(stdout=stdout, stderr=stderr, returncode=0, ok=True)


def _err(stderr: str = "", stdout: str = "", rc: int = 1) -> SSHResult:
    return SSHResult(stdout=stdout, stderr=stderr, returncode=rc, ok=False)


class TestNvmeListDevices:
    @patch("nvme_mcp.server.ssh_exec")
    def test_json_output(self, mock_ssh):
        json_data = {
            "Devices": [
                {
                    "DevicePath": "/dev/nvme0n1",
                    "ModelNumber": "Samsung 980 PRO",
                    "SerialNumber": "S1234567",
                },
                {
                    "DevicePath": "/dev/nvme1n1",
                    "ModelNumber": "WD Black",
                    "SerialNumber": "W9876543",
                },
            ]
        }
        mock_ssh.return_value = _ok(json.dumps(json_data))
        result = nvme_list_devices()
        assert "/dev/nvme0n1" in result
        assert "Samsung 980 PRO" in result
        assert "/dev/nvme1n1" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_json_lowercase_keys(self, mock_ssh):
        json_data = {
            "devices": [
                {"devicepath": "/dev/nvme0n1", "modelnumber": "Test", "serialnumber": "SN1"}
            ]
        }
        mock_ssh.return_value = _ok(json.dumps(json_data))
        result = nvme_list_devices()
        assert "/dev/nvme0n1" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_plaintext_fallback(self, mock_ssh):
        # First call (JSON) fails, second call (plain text) succeeds
        mock_ssh.side_effect = [
            _err(stderr="unknown option"),
            _ok("Node             SN          Model\n/dev/nvme0n1     SN123       TestSSD\n"),
        ]
        result = nvme_list_devices()
        assert "/dev/nvme0n1" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_no_devices(self, mock_ssh):
        json_data = {"Devices": []}
        mock_ssh.return_value = _ok(json.dumps(json_data))
        result = nvme_list_devices()
        assert "No NVMe devices found" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_ssh_failure(self, mock_ssh):
        mock_ssh.side_effect = [
            _err(stderr="connection refused"),
            _err(stderr="connection refused"),
        ]
        result = nvme_list_devices()
        assert "ERROR" in result


class TestNvmeExec:
    @patch("nvme_mcp.server.ssh_exec")
    def test_prepends_nvme(self, mock_ssh):
        mock_ssh.return_value = _ok("controller info...")
        nvme_exec("id-ctrl /dev/nvme0")
        mock_ssh.assert_called_once_with(
            "nvme id-ctrl /dev/nvme0", target=None, timeout=30
        )

    @patch("nvme_mcp.server.ssh_exec")
    def test_custom_timeout(self, mock_ssh):
        mock_ssh.return_value = _ok()
        nvme_exec("read /dev/nvme0 --start-block=0", timeout=120)
        mock_ssh.assert_called_once_with(
            "nvme read /dev/nvme0 --start-block=0", target=None, timeout=120
        )

    @patch("nvme_mcp.server.ssh_exec")
    def test_passes_target(self, mock_ssh):
        mock_ssh.return_value = _ok("ok")
        nvme_exec("list", target="backup-pc")
        mock_ssh.assert_called_once_with(
            "nvme list", target="backup-pc", timeout=30
        )


class TestShellExec:
    @patch("nvme_mcp.server.ssh_exec")
    def test_sync_mode(self, mock_ssh):
        mock_ssh.return_value = _ok("dmesg output")
        result = shell_exec("dmesg | grep nvme")
        assert result == "dmesg output"
        mock_ssh.assert_called_once_with(
            "dmesg | grep nvme", target=None, timeout=30
        )

    @patch("nvme_mcp.server.ssh_exec")
    def test_background_mode(self, mock_ssh):
        mock_ssh.return_value = _ok("12345\n")
        result = shell_exec("fio --runtime=300", background=True)
        parsed = json.loads(result)
        assert parsed["pid"] == "12345"
        assert "/tmp/nvme_mcp_" in parsed["output_file"]
        assert ".log" in parsed["output_file"]

        # Verify the nohup wrapping
        call_args = mock_ssh.call_args
        cmd = call_args[0][0]
        assert cmd.startswith("nohup fio --runtime=300 >")
        assert "& echo $!" in cmd

    @patch("nvme_mcp.server.ssh_exec")
    def test_background_failure(self, mock_ssh):
        mock_ssh.return_value = _err(stderr="permission denied")
        result = shell_exec("fio test", background=True)
        assert "ERROR" in result


class TestFileRead:
    @patch("nvme_mcp.server.ssh_exec")
    def test_default_offset_limit(self, mock_ssh):
        mock_ssh.side_effect = [
            _ok("500\n"),  # wc -l
            _ok("line1\nline2\nline3\n"),  # sed
        ]
        result = file_read("/tmp/output.log")
        assert "[lines 1-200 of 500]" in result
        assert "line1" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_custom_offset_limit(self, mock_ssh):
        mock_ssh.side_effect = [
            _ok("1000\n"),
            _ok("content here\n"),
        ]
        result = file_read("/tmp/big.log", offset=100, limit=50)
        assert "[lines 101-150 of 1000]" in result

    @patch("nvme_mcp.server.ssh_exec")
    def test_file_not_found(self, mock_ssh):
        mock_ssh.side_effect = [
            _ok("0\n"),
            _err(stderr="No such file or directory"),
        ]
        result = file_read("/tmp/missing.txt")
        assert "ERROR" in result


class TestFileTransfer:
    @patch("nvme_mcp.server.get_download_dir")
    @patch("nvme_mcp.server.scp_download")
    def test_success(self, mock_scp, mock_dir, tmp_path):
        mock_dir.return_value = tmp_path
        mock_scp.return_value = _ok()
        result = file_transfer("/tmp/result.json")
        assert "Downloaded to:" in result
        assert "result.json" in result

        # Verify SCP was called with correct paths
        mock_scp.assert_called_once()
        call_args = mock_scp.call_args
        assert call_args[0][0] == "/tmp/result.json"
        assert str(tmp_path / "result.json") in call_args[0][1]

    @patch("nvme_mcp.server.get_download_dir")
    @patch("nvme_mcp.server.scp_download")
    def test_failure(self, mock_scp, mock_dir, tmp_path):
        mock_dir.return_value = tmp_path
        mock_scp.return_value = _err(stderr="permission denied")
        result = file_transfer("/tmp/secret.bin")
        assert "ERROR" in result


class TestFileUpload:
    @patch("nvme_mcp.server.scp_upload")
    @patch("nvme_mcp.server.os.path.getsize", return_value=1048576)
    @patch("nvme_mcp.server.os.path.isfile", return_value=True)
    def test_success(self, mock_isfile, mock_size, mock_scp):
        mock_scp.return_value = _ok()
        result = file_upload("/local/fw.bin", "/tmp/fw.bin")
        assert "Uploaded" in result
        assert "1048576 bytes" in result
        assert "/tmp/fw.bin" in result
        mock_scp.assert_called_once_with("/local/fw.bin", "/tmp/fw.bin", target=None)

    @patch("nvme_mcp.server.os.path.isfile", return_value=False)
    def test_local_file_not_found(self, mock_isfile):
        result = file_upload("/local/missing.bin", "/tmp/fw.bin")
        assert "ERROR" in result
        assert "not found" in result

    @patch("nvme_mcp.server.scp_upload")
    @patch("nvme_mcp.server.os.path.isfile", return_value=True)
    def test_scp_failure(self, mock_isfile, mock_scp):
        mock_scp.return_value = _err(stderr="permission denied")
        result = file_upload("/local/fw.bin", "/tmp/fw.bin")
        assert "ERROR" in result

    @patch("nvme_mcp.server.scp_upload")
    @patch("nvme_mcp.server.os.path.getsize", return_value=512)
    @patch("nvme_mcp.server.os.path.isfile", return_value=True)
    def test_passes_target(self, mock_isfile, mock_size, mock_scp):
        mock_scp.return_value = _ok()
        file_upload("/local/fw.bin", "/tmp/fw.bin", target="backup-pc")
        mock_scp.assert_called_once_with("/local/fw.bin", "/tmp/fw.bin", target="backup-pc")
