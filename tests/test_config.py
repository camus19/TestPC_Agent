"""Tests for nvme_mcp.config module."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from nvme_mcp import config


@pytest.fixture
def hosts_file(tmp_path):
    """Create a temporary hosts.json file."""
    data = {
        "default_host": "test-pc",
        "hosts": {
            "test-pc": {"host": "192.168.1.100", "user": "testuser"},
            "backup-pc": {"host": "192.168.1.200", "user": "admin"},
        },
    }
    f = tmp_path / "hosts.json"
    f.write_text(json.dumps(data))
    return str(f)


class TestGetBaseDir:
    def test_normal_python(self):
        base = config.get_base_dir()
        # Should point to the project root (parent of nvme_mcp/)
        assert base.is_dir()

    @patch.object(config.sys, "frozen", True, create=True)
    @patch.object(config.sys, "executable", "/opt/nvme-mcp/nvme-mcp")
    def test_frozen_pyinstaller(self):
        base = config.get_base_dir()
        assert base == Path("/opt/nvme-mcp")


class TestLoadHosts:
    def test_load_success(self, hosts_file):
        with patch.object(config, "HOSTS_FILE_PATH", hosts_file):
            data = config.load_hosts()
            assert data["default_host"] == "test-pc"
            assert "test-pc" in data["hosts"]
            assert data["hosts"]["test-pc"]["host"] == "192.168.1.100"

    def test_file_not_found(self, tmp_path):
        with patch.object(config, "HOSTS_FILE_PATH", str(tmp_path / "missing.json")):
            with pytest.raises(FileNotFoundError, match="hosts.json not found"):
                config.load_hosts()


class TestGetHostConfig:
    def test_default_host(self, hosts_file):
        with patch.object(config, "HOSTS_FILE_PATH", hosts_file):
            alias, cfg = config.get_host_config()
            assert alias == "test-pc"
            assert cfg["host"] == "192.168.1.100"
            assert cfg["user"] == "testuser"

    def test_explicit_target(self, hosts_file):
        with patch.object(config, "HOSTS_FILE_PATH", hosts_file):
            alias, cfg = config.get_host_config("backup-pc")
            assert alias == "backup-pc"
            assert cfg["host"] == "192.168.1.200"

    def test_unknown_target(self, hosts_file):
        with patch.object(config, "HOSTS_FILE_PATH", hosts_file):
            with pytest.raises(ValueError, match="Unknown target 'nonexistent'"):
                config.get_host_config("nonexistent")

    def test_no_default_host(self, tmp_path):
        data = {"hosts": {"pc1": {"host": "1.2.3.4", "user": "u"}}}
        f = tmp_path / "hosts.json"
        f.write_text(json.dumps(data))
        with patch.object(config, "HOSTS_FILE_PATH", str(f)):
            with pytest.raises(ValueError, match="No target specified"):
                config.get_host_config()


class TestGetSshKeyPath:
    def test_expands_tilde(self):
        with patch.object(config, "SSH_KEY_PATH", "~/.ssh/id_nvme"):
            result = config.get_ssh_key_path()
            assert "~" not in result
            assert result.endswith(".ssh/id_nvme")

    def test_env_override(self):
        with patch.object(config, "SSH_KEY_PATH", "/custom/key"):
            result = config.get_ssh_key_path()
            assert result == "/custom/key"


class TestGetDownloadDir:
    def test_creates_directory(self, tmp_path):
        d = tmp_path / "downloads"
        with patch.object(config, "DOWNLOAD_DIR", str(d)):
            result = config.get_download_dir()
            assert result == d
            assert d.is_dir()

    def test_existing_directory(self, tmp_path):
        with patch.object(config, "DOWNLOAD_DIR", str(tmp_path)):
            result = config.get_download_dir()
            assert result == tmp_path
