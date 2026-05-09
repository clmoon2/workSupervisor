"""Tests for the text report generator."""
from __future__ import annotations

from io import StringIO

from rich.console import Console

from keylog.display.report import print_report
from keylog.storage.database import Database


class TestPrintReport:
    def _capture_report(self, db: Database, **kwargs: object) -> str:
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=120)
        print_report(db, console=console, **kwargs)  # type: ignore[arg-type]
        return buf.getvalue()

    def test_empty_db(self, tmp_db: Database) -> None:
        output = self._capture_report(tmp_db)
        assert "Not enough data" in output

    def test_with_data(self, populated_db: Database) -> None:
        output = self._capture_report(populated_db)
        # Should contain key sections
        assert "WPM" in output
        assert "Accuracy" in output

    def test_large_dataset(self, large_db: Database) -> None:
        output = self._capture_report(large_db)
        # Should have full report with all sections
        assert "Typing Analysis" in output
        assert "Weakest Keys" in output
        assert "Recommendations" in output

    def test_session_filter(self, populated_db: Database) -> None:
        sessions = populated_db.get_sessions()
        sid = sessions[0]["id"]
        output = self._capture_report(populated_db, session_id=sid)
        assert "WPM" in output
