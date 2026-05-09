"""Tests for SQLite database layer."""
from __future__ import annotations

from pathlib import Path

import pytest

from keylog.capture.events import EventType, KeyEvent
from keylog.storage.database import Database


class TestDatabaseInit:
    def test_creates_db_file(self, tmp_path: Path) -> None:
        db_path = tmp_path / "new.db"
        db = Database(path=db_path)
        assert db_path.exists()
        db.close()

    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        db_path = tmp_path / "deep" / "nested" / "dir" / "test.db"
        db = Database(path=db_path)
        assert db_path.exists()
        db.close()

    def test_schema_created(self, tmp_db: Database) -> None:
        conn = tmp_db._get_conn()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {t["name"] for t in tables}
        assert "sessions" in table_names
        assert "keystrokes" in table_names
        assert "key_stats" in table_names
        assert "bigram_stats" in table_names

    def test_idempotent_init(self, tmp_path: Path) -> None:
        db_path = tmp_path / "idem.db"
        db1 = Database(path=db_path)
        db1.close()
        # Reopening should not fail
        db2 = Database(path=db_path)
        db2.close()


class TestSessions:
    def test_start_session(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session(context="test")
        assert isinstance(sid, int)
        assert sid > 0

    def test_end_session(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_events_batch([
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
        ])
        tmp_db.end_session(sid)
        sessions = tmp_db.get_sessions()
        assert len(sessions) == 1
        assert sessions[0]["end_time"] is not None
        assert sessions[0]["total_keystrokes"] == 2

    def test_multiple_sessions(self, tmp_db: Database) -> None:
        s1 = tmp_db.start_session(context="session1")
        s2 = tmp_db.start_session(context="session2")
        assert s1 != s2
        sessions = tmp_db.get_sessions()
        assert len(sessions) == 2

    def test_session_context(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session(context="capture")
        sessions = tmp_db.get_sessions()
        assert sessions[0]["context"] == "capture"

    def test_session_no_context(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        sessions = tmp_db.get_sessions()
        assert sessions[0]["context"] is None


class TestKeystrokes:
    def test_insert_single_batch(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("a", 65, EventType.RELEASE, 1050.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        press_events = tmp_db.get_press_events(session_id=sid)
        assert len(press_events) == 1
        assert press_events[0]["key"] == "a"

    def test_insert_empty_batch(self, tmp_db: Database) -> None:
        tmp_db.insert_events_batch([])
        assert tmp_db.get_total_keystrokes() == 0

    def test_get_press_events_ordered(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("c", 67, EventType.PRESS, 3000.0, sid),
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 2000.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = tmp_db.get_press_events()
        assert [r["key"] for r in result] == ["a", "b", "c"]

    def test_get_press_events_since(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 2000.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 3000.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = tmp_db.get_press_events(since_ms=2000.0)
        assert len(result) == 2

    def test_get_press_events_by_session(self, tmp_db: Database) -> None:
        s1 = tmp_db.start_session()
        s2 = tmp_db.start_session()
        tmp_db.insert_events_batch([
            KeyEvent("a", 65, EventType.PRESS, 1000.0, s1),
            KeyEvent("b", 66, EventType.PRESS, 2000.0, s2),
        ])
        result = tmp_db.get_press_events(session_id=s1)
        assert len(result) == 1
        assert result[0]["key"] == "a"

    def test_total_keystrokes(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("a", 65, EventType.RELEASE, 1050.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 2000.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        # Total counts only press events
        assert tmp_db.get_total_keystrokes() == 2

    def test_total_keystrokes_since(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_events_batch([
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 5000.0, sid),
        ])
        assert tmp_db.get_total_keystrokes(since_ms=3000.0) == 1


class TestMaterializedStats:
    def test_upsert_key_stats(self, tmp_db: Database) -> None:
        stats = [
            {"key": "a", "count": 100, "avg_latency_ms": 120.5,
             "median_latency_ms": 115.0, "p95_latency_ms": 200.0,
             "std_dev_ms": 30.0, "error_rate": 0.02},
        ]
        tmp_db.upsert_key_stats("daily", "2026-03-28", stats)
        # Upsert again should not fail
        stats[0]["count"] = 150
        tmp_db.upsert_key_stats("daily", "2026-03-28", stats)

        history = tmp_db.get_key_stats_history("a", period="daily")
        assert len(history) == 1
        assert history[0]["count"] == 150

    def test_upsert_bigram_stats(self, tmp_db: Database) -> None:
        stats = [
            {"key_from": "t", "key_to": "h", "count": 50,
             "avg_latency_ms": 100.0, "median_latency_ms": 95.0,
             "p95_latency_ms": 160.0, "std_dev_ms": 20.0},
        ]
        tmp_db.upsert_bigram_stats("daily", "2026-03-28", stats)
        # Should not raise
