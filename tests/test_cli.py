"""Tests for the CLI commands."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from keylog.cli import main


class TestCli:
    def setup_method(self) -> None:
        self.runner = CliRunner()

    def test_help(self) -> None:
        result = self.runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "keylog" in result.output

    def test_subcommands_listed(self) -> None:
        result = self.runner.invoke(main, ["--help"])
        for cmd in ["capture", "stop", "status", "analyze", "dashboard",
                     "history", "practice", "export"]:
            assert cmd in result.output

    def test_status_not_running(self, tmp_path: Path) -> None:
        with patch("keylog.capture.daemon.PID_FILE", tmp_path / "no.pid"):
            result = self.runner.invoke(main, ["status"])
            assert result.exit_code == 0
            assert "Not running" in result.output

    def test_stop_not_running(self, tmp_path: Path) -> None:
        with patch("keylog.capture.daemon.PID_FILE", tmp_path / "no.pid"):
            result = self.runner.invoke(main, ["stop"])
            assert result.exit_code == 0
            assert "No capture daemon" in result.output

    def test_analyze_empty_db(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.db"
        result = self.runner.invoke(main, ["--db", str(db_path), "analyze"])
        assert result.exit_code == 0
        assert "Not enough data" in result.output

    def test_history_empty_db(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.db"
        result = self.runner.invoke(main, ["--db", str(db_path), "history"])
        assert result.exit_code == 0
        assert "No sessions" in result.output

    def test_export_json_empty(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.db"
        result = self.runner.invoke(main, ["--db", str(db_path), "export"])
        assert result.exit_code == 0
        assert "No data" in result.output

    def test_export_json_with_data(self, tmp_path: Path) -> None:
        from keylog.capture.events import EventType, KeyEvent
        from keylog.storage.database import Database

        db_path = tmp_path / "test.db"
        db = Database(path=db_path)
        sid = db.start_session()
        db.insert_events_batch([
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
        ])
        db.close()

        result = self.runner.invoke(main, ["--db", str(db_path), "export"])
        assert result.exit_code == 0
        assert '"key": "a"' in result.output

    def test_export_csv(self, tmp_path: Path) -> None:
        from keylog.capture.events import EventType, KeyEvent
        from keylog.storage.database import Database

        db_path = tmp_path / "test.db"
        db = Database(path=db_path)
        sid = db.start_session()
        db.insert_events_batch([
            KeyEvent("b", 66, EventType.PRESS, 1000.0, sid),
        ])
        db.close()

        result = self.runner.invoke(main, ["--db", str(db_path), "export", "--format", "csv"])
        assert result.exit_code == 0
        assert "session_id,key" in result.output

    def test_export_to_file(self, tmp_path: Path) -> None:
        from keylog.capture.events import EventType, KeyEvent
        from keylog.storage.database import Database

        db_path = tmp_path / "test.db"
        db = Database(path=db_path)
        sid = db.start_session()
        db.insert_events_batch([
            KeyEvent("c", 67, EventType.PRESS, 1000.0, sid),
        ])
        db.close()

        out_file = tmp_path / "out.json"
        result = self.runner.invoke(main, [
            "--db", str(db_path), "export", "-o", str(out_file),
        ])
        assert result.exit_code == 0
        assert out_file.exists()
        assert "c" in out_file.read_text()

    def test_analyze_with_days_flag(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        result = self.runner.invoke(main, ["--db", str(db_path), "analyze", "--days", "7"])
        assert result.exit_code == 0

    def test_custom_db_path(self, tmp_path: Path) -> None:
        db_path = tmp_path / "custom.db"
        result = self.runner.invoke(main, ["--db", str(db_path), "history"])
        assert result.exit_code == 0
