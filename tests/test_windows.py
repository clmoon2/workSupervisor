"""Tests for active window detection, window activity tracking, and typing-only filtering."""
from __future__ import annotations

import time

import pytest

from keylog.capture.events import EventType, KeyEvent
from keylog.storage.database import Database


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_with_windows(tmp_db: Database) -> Database:
    """Database with keystrokes spread across two windows: an editor and a game.

    Timeline (all ms):
      0-1000     editor  (typing: a b c d e f g h i j)
      1000-2000  game    (gaming: w a s d w a s d w a)
      2000-3000  editor  (typing: k l m n o p q r s t)
    """
    sid = tmp_db.start_session(context="test")

    # -- window activity records --
    # Editor window: 0 - 1000
    w1 = tmp_db.insert_window_activity(
        session_id=sid,
        window_title="main.py - Visual Studio Code",
        process_name="code.exe",
        started_ms=0.0,
    )
    tmp_db.end_window_activity(w1, 1000.0)

    # Game window: 1000 - 2000
    w2 = tmp_db.insert_window_activity(
        session_id=sid,
        window_title="VALORANT",
        process_name="valorant.exe",
        started_ms=1000.0,
    )
    tmp_db.end_window_activity(w2, 2000.0)

    # Editor window again: 2000 - 3000
    w3 = tmp_db.insert_window_activity(
        session_id=sid,
        window_title="main.py - Visual Studio Code",
        process_name="code.exe",
        started_ms=2000.0,
    )
    tmp_db.end_window_activity(w3, 3000.0)

    # -- keystrokes: 10 in each window segment --
    events: list[KeyEvent] = []

    # Editor segment 1: timestamps 50, 150, ..., 950
    for i, ch in enumerate("abcdefghij"):
        events.append(KeyEvent(
            key=ch, key_code=ord(ch),
            event_type=EventType.PRESS,
            timestamp_ms=50.0 + i * 100,
            session_id=sid,
        ))

    # Game segment: timestamps 1050, 1150, ..., 1950
    for i, ch in enumerate("wasdwasdwa"):
        events.append(KeyEvent(
            key=ch, key_code=ord(ch),
            event_type=EventType.PRESS,
            timestamp_ms=1050.0 + i * 100,
            session_id=sid,
        ))

    # Editor segment 2: timestamps 2050, 2150, ..., 2950
    for i, ch in enumerate("klmnopqrst"):
        events.append(KeyEvent(
            key=ch, key_code=ord(ch),
            event_type=EventType.PRESS,
            timestamp_ms=2050.0 + i * 100,
            session_id=sid,
        ))

    tmp_db.insert_events_batch(events)
    tmp_db.end_session(sid)
    return tmp_db


# ---------------------------------------------------------------------------
# Schema tests
# ---------------------------------------------------------------------------

class TestWindowSchema:
    def test_window_tables_exist(self, tmp_db: Database) -> None:
        conn = tmp_db._get_conn()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {t["name"] for t in tables}
        assert "window_activity" in table_names
        assert "window_rules" in table_names

    def test_window_indexes_exist(self, tmp_db: Database) -> None:
        conn = tmp_db._get_conn()
        indexes = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
        index_names = {i["name"] for i in indexes}
        assert "idx_wa_session" in index_names
        assert "idx_wa_time" in index_names


# ---------------------------------------------------------------------------
# Window activity CRUD
# ---------------------------------------------------------------------------

class TestWindowActivity:
    def test_insert_and_retrieve(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        wid = tmp_db.insert_window_activity(
            session_id=sid,
            window_title="Test Window",
            process_name="test.exe",
            started_ms=1000.0,
        )
        assert isinstance(wid, int)
        assert wid > 0

        activities = tmp_db.get_window_activity(session_id=sid)
        assert len(activities) == 1
        assert activities[0]["window_title"] == "Test Window"
        assert activities[0]["process_name"] == "test.exe"
        assert activities[0]["started_ms"] == 1000.0
        assert activities[0]["ended_ms"] is None

    def test_end_activity(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        wid = tmp_db.insert_window_activity(
            session_id=sid,
            window_title="Editor",
            process_name="code.exe",
            started_ms=1000.0,
        )
        tmp_db.end_window_activity(wid, 2000.0)

        activities = tmp_db.get_window_activity(session_id=sid)
        assert activities[0]["ended_ms"] == 2000.0

    def test_multiple_activities(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_window_activity(sid, "A", "a.exe", 1000.0)
        tmp_db.insert_window_activity(sid, "B", "b.exe", 2000.0)
        tmp_db.insert_window_activity(sid, "C", "c.exe", 3000.0)

        activities = tmp_db.get_window_activity(session_id=sid)
        assert len(activities) == 3
        # Ordered by started_ms
        assert activities[0]["process_name"] == "a.exe"
        assert activities[2]["process_name"] == "c.exe"

    def test_filter_by_since_ms(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_window_activity(sid, "Old", "old.exe", 1000.0)
        tmp_db.insert_window_activity(sid, "New", "new.exe", 5000.0)

        activities = tmp_db.get_window_activity(session_id=sid, since_ms=3000.0)
        assert len(activities) == 1
        assert activities[0]["process_name"] == "new.exe"

    def test_filter_by_session(self, tmp_db: Database) -> None:
        s1 = tmp_db.start_session()
        s2 = tmp_db.start_session()
        tmp_db.insert_window_activity(s1, "S1", "s1.exe", 1000.0)
        tmp_db.insert_window_activity(s2, "S2", "s2.exe", 2000.0)

        activities = tmp_db.get_window_activity(session_id=s1)
        assert len(activities) == 1
        assert activities[0]["process_name"] == "s1.exe"


# ---------------------------------------------------------------------------
# Window rules CRUD
# ---------------------------------------------------------------------------

class TestWindowRules:
    def test_add_rule(self, tmp_db: Database) -> None:
        tmp_db.add_window_rule("valorant.exe", is_typing=False)
        rules = tmp_db.get_window_rules()
        assert len(rules) == 1
        assert rules[0]["pattern"] == "valorant.exe"
        assert rules[0]["is_typing"] == 0
        assert rules[0]["match_field"] == "process_name"

    def test_add_rule_typing(self, tmp_db: Database) -> None:
        tmp_db.add_window_rule("code.exe", is_typing=True)
        rules = tmp_db.get_window_rules()
        assert rules[0]["is_typing"] == 1

    def test_add_rule_window_title_field(self, tmp_db: Database) -> None:
        tmp_db.add_window_rule("VALORANT", is_typing=False, match_field="window_title")
        rules = tmp_db.get_window_rules()
        assert rules[0]["match_field"] == "window_title"

    def test_upsert_rule(self, tmp_db: Database) -> None:
        """Adding a rule with the same pattern should update it."""
        tmp_db.add_window_rule("game.exe", is_typing=False)
        tmp_db.add_window_rule("game.exe", is_typing=True)
        rules = tmp_db.get_window_rules()
        assert len(rules) == 1
        assert rules[0]["is_typing"] == 1

    def test_remove_rule(self, tmp_db: Database) -> None:
        tmp_db.add_window_rule("game.exe", is_typing=False)
        assert tmp_db.remove_window_rule("game.exe") is True
        assert len(tmp_db.get_window_rules()) == 0

    def test_remove_nonexistent_rule(self, tmp_db: Database) -> None:
        assert tmp_db.remove_window_rule("nope.exe") is False

    def test_multiple_rules(self, tmp_db: Database) -> None:
        tmp_db.add_window_rule("valorant.exe", is_typing=False)
        tmp_db.add_window_rule("csgo.exe", is_typing=False)
        tmp_db.add_window_rule("code.exe", is_typing=True)
        rules = tmp_db.get_window_rules()
        assert len(rules) == 3


# ---------------------------------------------------------------------------
# Window summary
# ---------------------------------------------------------------------------

class TestWindowSummary:
    def test_summary(self, db_with_windows: Database) -> None:
        summary = db_with_windows.get_window_summary()
        assert len(summary) >= 2  # code.exe and valorant.exe

        by_name = {s["process_name"]: s for s in summary}
        assert "code.exe" in by_name
        assert "valorant.exe" in by_name
        # code.exe has two segments
        assert by_name["code.exe"]["segments"] == 2
        assert by_name["valorant.exe"]["segments"] == 1

    def test_summary_with_since(self, db_with_windows: Database) -> None:
        # Only get activity from 1500ms onward -- should exclude first editor window
        summary = db_with_windows.get_window_summary(since_ms=1500.0)
        by_name = {s["process_name"]: s for s in summary}
        # First editor segment started at 0, should be excluded
        if "code.exe" in by_name:
            assert by_name["code.exe"]["segments"] == 1

    def test_summary_empty(self, tmp_db: Database) -> None:
        assert tmp_db.get_window_summary() == []


# ---------------------------------------------------------------------------
# Typing time ranges
# ---------------------------------------------------------------------------

class TestTypingTimeRanges:
    def test_no_rules_returns_all(self, db_with_windows: Database) -> None:
        """With no rules, all window segments are included."""
        ranges = db_with_windows.get_typing_time_ranges()
        assert len(ranges) == 3

    def test_exclude_game(self, db_with_windows: Database) -> None:
        """After excluding valorant, only editor ranges remain."""
        db_with_windows.add_window_rule("valorant.exe", is_typing=False)
        ranges = db_with_windows.get_typing_time_ranges()
        assert len(ranges) == 2
        # Both should be editor ranges
        for start, end in ranges:
            assert start in (0.0, 2000.0)

    def test_exclude_by_title(self, db_with_windows: Database) -> None:
        """Rules can match on window_title too."""
        db_with_windows.add_window_rule("VALORANT", is_typing=False, match_field="window_title")
        ranges = db_with_windows.get_typing_time_ranges()
        assert len(ranges) == 2

    def test_case_insensitive(self, db_with_windows: Database) -> None:
        """Pattern matching is case-insensitive."""
        db_with_windows.add_window_rule("Valorant.EXE", is_typing=False)
        ranges = db_with_windows.get_typing_time_ranges()
        assert len(ranges) == 2

    def test_no_window_data(self, tmp_db: Database) -> None:
        """With no window_activity records, returns empty."""
        ranges = tmp_db.get_typing_time_ranges()
        assert ranges == []


# ---------------------------------------------------------------------------
# Typing-only event filtering
# ---------------------------------------------------------------------------

class TestTypingOnlyFiltering:
    def test_no_rules_returns_all_events(self, db_with_windows: Database) -> None:
        """Without rules, typing-only falls back to all events."""
        all_events = db_with_windows.get_press_events()
        typing_events = db_with_windows.get_press_events_typing_only()
        assert len(typing_events) == len(all_events)

    def test_excludes_game_events(self, db_with_windows: Database) -> None:
        """After excluding valorant, gaming keystrokes are filtered out."""
        db_with_windows.add_window_rule("valorant.exe", is_typing=False)

        all_events = db_with_windows.get_press_events()
        typing_events = db_with_windows.get_press_events_typing_only()

        assert len(all_events) == 30  # 10 + 10 + 10
        assert len(typing_events) == 20  # only editor segments

    def test_excluded_keys_are_correct(self, db_with_windows: Database) -> None:
        """Verify the excluded events are actually the gaming ones (WASD)."""
        db_with_windows.add_window_rule("valorant.exe", is_typing=False)
        typing_events = db_with_windows.get_press_events_typing_only()
        typing_keys = {e["key"] for e in typing_events}

        # Editor typed a-j and k-t, no w in there (w only appears in game segment)
        assert "w" not in typing_keys

    def test_fallback_when_no_window_data(self, tmp_db: Database) -> None:
        """When there's no window_activity at all, returns all events."""
        sid = tmp_db.start_session()
        tmp_db.insert_events_batch([
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
        ])

        all_events = tmp_db.get_press_events()
        typing_events = tmp_db.get_press_events_typing_only()
        assert len(typing_events) == len(all_events)

    def test_session_filter_with_typing_only(self, db_with_windows: Database) -> None:
        """typing_only respects session_id filter."""
        db_with_windows.add_window_rule("valorant.exe", is_typing=False)
        sessions = db_with_windows.get_sessions()
        sid = sessions[0]["id"]

        typing_events = db_with_windows.get_press_events_typing_only(session_id=sid)
        assert len(typing_events) == 20


# ---------------------------------------------------------------------------
# Metrics with typing_only
# ---------------------------------------------------------------------------

class TestMetricsTypingOnly:
    def test_wpm_typing_only(self, db_with_windows: Database) -> None:
        from keylog.analysis.metrics import compute_wpm

        db_with_windows.add_window_rule("valorant.exe", is_typing=False)

        wpm_all = compute_wpm(db_with_windows)
        wpm_typing = compute_wpm(db_with_windows, typing_only=True)

        # Both should be > 0
        assert wpm_all > 0
        assert wpm_typing > 0

    def test_accuracy_typing_only(self, db_with_windows: Database) -> None:
        from keylog.analysis.metrics import compute_accuracy

        db_with_windows.add_window_rule("valorant.exe", is_typing=False)

        acc = compute_accuracy(db_with_windows, typing_only=True)
        # No backspaces in our test data, so accuracy should be 100%
        assert acc == 100.0

    def test_key_metrics_typing_only(self, db_with_windows: Database) -> None:
        from keylog.analysis.metrics import compute_key_metrics

        db_with_windows.add_window_rule("valorant.exe", is_typing=False)

        metrics = compute_key_metrics(db_with_windows, typing_only=True, min_samples=1)
        metric_keys = {m.key for m in metrics}

        # 'w' only appears in game segment, should not be in typing metrics
        assert "w" not in metric_keys


# ---------------------------------------------------------------------------
# Window module (non-Windows graceful degradation)
# ---------------------------------------------------------------------------

class TestWindowModule:
    def test_get_active_window_returns_none_on_linux(self) -> None:
        """On Linux (non-Windows), get_active_window returns None."""
        from keylog.capture.window import get_active_window
        # We're running tests on Linux/WSL, so this should return None
        result = get_active_window()
        assert result is None

    def test_window_info_dataclass(self) -> None:
        from keylog.capture.window import WindowInfo
        info = WindowInfo(title="Test", process_name="test.exe", pid=1234)
        assert info.title == "Test"
        assert info.process_name == "test.exe"
        assert info.pid == 1234
