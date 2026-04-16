"""Tests for nvme_mcp.ssh_client module."""

import subprocess
from unittest.mock import patch, MagicMock

import pytest

from nvme_mcp.ssh_client import ssh_exec, scp_download, scp_upload, format_result, SSHResult


@pytest.fixture(autouse=True)
def mock_host_config():
    """Mock get_host_config and get_ssh_key_path for all tests."""
    with (
        patch("nvme_mcp.ssh_client.get_host_config") as mock_ghc,
        patch("nvme_mcp.ssh_client.get_ssh_key_path") as mock_gsk,
    ):
        mock_ghc.return_value = ("test-pc", {"host": "192.168.1.100", "user": "testuser"})
        mock_gsk.return_value = "/home/user/.ssh/id_nvme"
        yield mock_ghc, mock_gsk


class TestSshExec:
    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="output data\n",
            stderr="",
            returncode=0,
        )
        r = ssh_exec("nvme list")
        assert r.ok is True
        assert r.stdout == "output data\n"
        assert r.returncode == 0

        # Verify SSH command structure
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == "ssh"
        assert "-o" in call_args
        assert "BatchMode=yes" in call_args
        assert "testuser@192.168.1.100" in call_args
        assert call_args[-1] == "nvme list"

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_command_failure(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="",
            stderr="command not found",
            returncode=127,
        )
        r = ssh_exec("bad-command")
        assert r.ok is False
        assert r.returncode == 127
        assert "command not found" in r.stderr

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=30)
        r = ssh_exec("long-command", timeout=30)
        assert r.ok is False
        assert r.returncode == -1
        assert "timed out after 30s" in r.stderr

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_ssh_not_found(self, mock_run):
        mock_run.side_effect = FileNotFoundError()
        r = ssh_exec("nvme list")
        assert r.ok is False
        assert "ssh command not found" in r.stderr

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_custom_timeout(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        ssh_exec("fio --runtime=300", timeout=600)
        assert mock_run.call_args[1]["timeout"] == 600

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_ssh_options(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        ssh_exec("echo test")
        cmd = mock_run.call_args[0][0]
        # Check all required SSH options are present
        cmd_str = " ".join(cmd)
        assert "StrictHostKeyChecking=no" in cmd_str
        assert "ConnectTimeout=5" in cmd_str
        assert "ServerAliveInterval=10" in cmd_str
        assert "BatchMode=yes" in cmd_str


class TestScpDownload:
    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        r = scp_download("/tmp/result.json", "/local/result.json")
        assert r.ok is True

        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "scp"
        assert "testuser@192.168.1.100:/tmp/result.json" in cmd
        assert "/local/result.json" in cmd

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="scp", timeout=60)
        r = scp_download("/tmp/big.bin", "/local/big.bin")
        assert r.ok is False
        assert "SCP timed out" in r.stderr


class TestScpUpload:
    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        r = scp_upload("/local/fw.bin", "/tmp/fw.bin")
        assert r.ok is True

        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "scp"
        assert "/local/fw.bin" in cmd
        assert "testuser@192.168.1.100:/tmp/fw.bin" in cmd

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="scp", timeout=60)
        r = scp_upload("/local/big.bin", "/tmp/big.bin")
        assert r.ok is False
        assert "SCP upload timed out" in r.stderr

    @patch("nvme_mcp.ssh_client.subprocess.run")
    def test_scp_not_found(self, mock_run):
        mock_run.side_effect = FileNotFoundError()
        r = scp_upload("/local/fw.bin", "/tmp/fw.bin")
        assert r.ok is False
        assert "scp command not found" in r.stderr


class TestFormatResult:
    def test_success_with_output(self):
        r = SSHResult(stdout="hello world\n", stderr="", returncode=0, ok=True)
        assert format_result(r) == "hello world"

    def test_success_no_output(self):
        r = SSHResult(stdout="", stderr="", returncode=0, ok=True)
        assert format_result(r) == "(no output)"

    def test_error_with_stderr(self):
        r = SSHResult(stdout="", stderr="connection refused", returncode=255, ok=False)
        result = format_result(r)
        assert "[ERROR rc=255]" in result
        assert "connection refused" in result

    def test_error_with_both(self):
        r = SSHResult(stdout="partial", stderr="failed", returncode=1, ok=False)
        result = format_result(r)
        assert "[ERROR rc=1]" in result
        assert "failed" in result
        assert "partial" in result
