"""Tests for daemon management utilities."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from keylog.capture.daemon import (
    DaemonStatus,
    _is_wsl,
    get_status,
)


class TestIsWsl:
    def test_detection(self) -> None:
        # Should return bool regardless of environment
        result = _is_wsl()
        assert isinstance(result, bool)

    def test_non_wsl_when_no_proc(self) -> None:
        with patch("pathlib.Path.read_text", side_effect=FileNotFoundError):
            assert _is_wsl() is False


class TestDaemonStatus:
    def test_status_not_running(self, tmp_path: Path) -> None:
        # Patch PID_FILE to a nonexistent path
        with patch("keylog.capture.daemon.PID_FILE", tmp_path / "no.pid"):
            status = get_status()
            assert status.running is False
            assert status.pid is None

    def test_status_stale_pid(self, tmp_path: Path) -> None:
        pid_file = tmp_path / "daemon.pid"
        info_file = tmp_path / "daemon.json"
        pid_file.write_text("99999999")  # Very unlikely to be a real PID

        with patch("keylog.capture.daemon.PID_FILE", pid_file), \
             patch("keylog.capture.daemon.INFO_FILE", info_file):
            status = get_status()
            assert status.running is False
            # Stale PID file should be cleaned up
            assert not pid_file.exists()

    def test_daemon_status_dataclass(self) -> None:
        status = DaemonStatus(running=True, pid=1234, db_path="/tmp/test.db",
                              started_at=1000.0, uptime_seconds=60.0)
        assert status.running is True
        assert status.pid == 1234
