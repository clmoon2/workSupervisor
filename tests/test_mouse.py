"""Tests for mouse event capture, storage, and habit analysis."""
from __future__ import annotations

import time

import pytest

from keylog.capture.events import EventType, KeyEvent, MouseEvent, MouseEventType
from keylog.storage.database import Database


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_with_mouse(tmp_db: Database) -> Database:
    """Database with keyboard, mouse, and window data simulating a work session.

    Timeline:
      0-2000     code.exe   (typing + mouse clicks)
      2000-4000  chrome.exe (browsing -- scrolling + clicks)
      4000-6000  code.exe   (more typing)
    """
    sid = tmp_db.start_session(context="test")

    # Window activity
    w1 = tmp_db.insert_window_activity(sid, "main.py - VS Code", "code.exe", 0.0)
    tmp_db.end_window_activity(w1, 2000.0)
    w2 = tmp_db.insert_window_activity(sid, "Google Chrome", "chrome.exe", 2000.0)
    tmp_db.end_window_activity(w2, 4000.0)
    w3 = tmp_db.insert_window_activity(sid, "main.py - VS Code", "code.exe", 4000.0)
    tmp_db.end_window_activity(w3, 6000.0)

    # Keystrokes in code.exe segments
    key_events: list[KeyEvent] = []
    for i in range(20):
        key_events.append(KeyEvent(
            key=chr(97 + i % 26), key_code=65 + i % 26,
            event_type=EventType.PRESS,
            timestamp_ms=100.0 + i * 90,
            session_id=sid,
        ))
    for i in range(20):
        key_events.append(KeyEvent(
            key=chr(97 + i % 26), key_code=65 + i % 26,
            event_type=EventType.PRESS,
            timestamp_ms=4100.0 + i * 90,
            session_id=sid,
        ))
    tmp_db.insert_events_batch(key_events)

    # Mouse events
    mouse_events: list[MouseEvent] = []

    # Clicks in code.exe (segment 1)
    for i in range(5):
        mouse_events.append(MouseEvent(
            event_type=MouseEventType.CLICK,
            x=100 + i * 50, y=200,
            button="left", pressed=True,
            timestamp_ms=500.0 + i * 300,
            session_id=sid,
        ))
        mouse_events.append(MouseEvent(
            event_type=MouseEventType.CLICK,
            x=100 + i * 50, y=200,
            button="left", pressed=False,
            timestamp_ms=550.0 + i * 300,
            session_id=sid,
        ))

    # Right click
    mouse_events.append(MouseEvent(
        event_type=MouseEventType.CLICK,
        x=300, y=400, button="right", pressed=True,
        timestamp_ms=1800.0, session_id=sid,
    ))

    # Scrolling in chrome.exe
    for i in range(10):
        mouse_events.append(MouseEvent(
            event_type=MouseEventType.SCROLL,
            x=500, y=300,
            scroll_dx=0, scroll_dy=-3,
            timestamp_ms=2100.0 + i * 150,
            session_id=sid,
        ))

    # Clicks in chrome.exe
    for i in range(3):
        mouse_events.append(MouseEvent(
            event_type=MouseEventType.CLICK,
            x=400, y=500, button="left", pressed=True,
            timestamp_ms=3000.0 + i * 200,
            session_id=sid,
        ))

    # Move samples across the session
    positions = [(0, 0), (100, 50), (300, 100), (600, 200), (800, 400), (1000, 500)]
    for i, (x, y) in enumerate(positions):
        mouse_events.append(MouseEvent(
            event_type=MouseEventType.MOVE_SAMPLE,
            x=x, y=y,
            timestamp_ms=i * 1000.0 + 50,
            session_id=sid,
        ))

    tmp_db.insert_mouse_events_batch(mouse_events)
    tmp_db.end_session(sid)
    return tmp_db


# ---------------------------------------------------------------------------
# MouseEvent dataclass
# ---------------------------------------------------------------------------

class TestMouseEvent:
    def test_creation(self) -> None:
        ev = MouseEvent(
            event_type=MouseEventType.CLICK,
            x=100, y=200,
            button="left", pressed=True,
            timestamp_ms=1000.0, session_id=1,
        )
        assert ev.event_type == MouseEventType.CLICK
        assert ev.x == 100
        assert ev.button == "left"
        assert ev.pressed is True

    def test_scroll_event(self) -> None:
        ev = MouseEvent(
            event_type=MouseEventType.SCROLL,
            x=0, y=0,
            scroll_dx=0, scroll_dy=-3,
            timestamp_ms=1000.0,
        )
        assert ev.scroll_dy == -3

    def test_move_sample(self) -> None:
        ev = MouseEvent(
            event_type=MouseEventType.MOVE_SAMPLE,
            x=500, y=300,
            timestamp_ms=1000.0,
        )
        assert ev.button is None
        assert ev.pressed is None

    def test_frozen(self) -> None:
        ev = MouseEvent(event_type=MouseEventType.CLICK, x=0, y=0)
        with pytest.raises(AttributeError):
            ev.x = 5  # type: ignore[misc]

    def test_now_ms(self) -> None:
        ts = MouseEvent.now_ms()
        assert ts > 0

    def test_enum_values(self) -> None:
        assert MouseEventType.CLICK.value == "click"
        assert MouseEventType.SCROLL.value == "scroll"
        assert MouseEventType.MOVE_SAMPLE.value == "move_sample"


# ---------------------------------------------------------------------------
# Mouse DB operations
# ---------------------------------------------------------------------------

class TestMouseDatabase:
    def test_schema_exists(self, tmp_db: Database) -> None:
        conn = tmp_db._get_conn()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        assert "mouse_events" in {t["name"] for t in tables}

    def test_indexes_exist(self, tmp_db: Database) -> None:
        conn = tmp_db._get_conn()
        indexes = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
        names = {i["name"] for i in indexes}
        assert "idx_me_session" in names
        assert "idx_me_ts" in names
        assert "idx_me_type" in names

    def test_insert_and_retrieve(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            MouseEvent(MouseEventType.CLICK, 100, 200, "left", True, 0, 0, 1000.0, sid),
            MouseEvent(MouseEventType.CLICK, 100, 200, "left", False, 0, 0, 1050.0, sid),
        ]
        tmp_db.insert_mouse_events_batch(events)
        result = tmp_db.get_mouse_events(session_id=sid)
        assert len(result) == 2
        assert result[0]["event_type"] == "click"
        assert result[0]["button"] == "left"
        assert result[0]["x"] == 100
        assert result[0]["pressed"] == 1

    def test_insert_empty_batch(self, tmp_db: Database) -> None:
        tmp_db.insert_mouse_events_batch([])
        assert tmp_db.get_mouse_events() == []

    def test_filter_by_event_type(self, db_with_mouse: Database) -> None:
        clicks = db_with_mouse.get_mouse_events(event_type="click")
        scrolls = db_with_mouse.get_mouse_events(event_type="scroll")
        moves = db_with_mouse.get_mouse_events(event_type="move_sample")
        assert len(clicks) > 0
        assert len(scrolls) > 0
        assert len(moves) > 0
        assert all(e["event_type"] == "click" for e in clicks)
        assert all(e["event_type"] == "scroll" for e in scrolls)

    def test_filter_by_since_ms(self, db_with_mouse: Database) -> None:
        all_events = db_with_mouse.get_mouse_events()
        recent = db_with_mouse.get_mouse_events(since_ms=3000.0)
        assert len(recent) < len(all_events)
        assert all(e["timestamp_ms"] >= 3000.0 for e in recent)

    def test_filter_by_session(self, tmp_db: Database) -> None:
        s1 = tmp_db.start_session()
        s2 = tmp_db.start_session()
        tmp_db.insert_mouse_events_batch([
            MouseEvent(MouseEventType.CLICK, 0, 0, "left", True, 0, 0, 1000.0, s1),
            MouseEvent(MouseEventType.CLICK, 0, 0, "left", True, 0, 0, 2000.0, s2),
        ])
        result = tmp_db.get_mouse_events(session_id=s1)
        assert len(result) == 1

    def test_click_count(self, db_with_mouse: Database) -> None:
        count = db_with_mouse.get_mouse_click_count()
        # 5 left clicks in code.exe + 1 right click + 3 in chrome = 9 presses
        assert count == 9

    def test_click_count_since(self, db_with_mouse: Database) -> None:
        count = db_with_mouse.get_mouse_click_count(since_ms=2500.0)
        # Only the 3 chrome clicks (at 3000, 3200, 3400)
        assert count == 3

    def test_scroll_total(self, db_with_mouse: Database) -> None:
        total = db_with_mouse.get_mouse_scroll_total()
        # 10 scroll events, each scroll_dy=-3, abs sum = 30
        assert total == 30

    def test_scroll_total_since(self, db_with_mouse: Database) -> None:
        total = db_with_mouse.get_mouse_scroll_total(since_ms=2500.0)
        # Some scrolls start at 2100, so filtering at 2500 gets fewer
        assert total > 0
        assert total <= 30

    def test_mouse_distance(self, db_with_mouse: Database) -> None:
        distance = db_with_mouse.get_mouse_distance()
        # 6 move_sample points, should be > 0
        assert distance > 0

    def test_mouse_distance_empty(self, tmp_db: Database) -> None:
        assert tmp_db.get_mouse_distance() == 0.0

    def test_mouse_distance_single_point(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_mouse_events_batch([
            MouseEvent(MouseEventType.MOVE_SAMPLE, 100, 200, None, None, 0, 0, 1000.0, sid),
        ])
        assert tmp_db.get_mouse_distance() == 0.0

    def test_ordering(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        tmp_db.insert_mouse_events_batch([
            MouseEvent(MouseEventType.CLICK, 0, 0, "left", True, 0, 0, 3000.0, sid),
            MouseEvent(MouseEventType.CLICK, 0, 0, "left", True, 0, 0, 1000.0, sid),
            MouseEvent(MouseEventType.CLICK, 0, 0, "left", True, 0, 0, 2000.0, sid),
        ])
        result = tmp_db.get_mouse_events(session_id=sid)
        timestamps = [e["timestamp_ms"] for e in result]
        assert timestamps == sorted(timestamps)


# ---------------------------------------------------------------------------
# Habits analysis
# ---------------------------------------------------------------------------

class TestHabitsAnalysis:
    def test_active_idle_computation(self) -> None:
        from keylog.analysis.habits import _compute_active_idle, IDLE_THRESHOLD_MS

        # Events every 100ms = all active
        keys = [{"timestamp_ms": i * 100.0} for i in range(10)]
        active, idle = _compute_active_idle(keys, [])
        assert active == 900.0
        assert idle == 0.0

    def test_active_idle_with_gap(self) -> None:
        from keylog.analysis.habits import _compute_active_idle, IDLE_THRESHOLD_MS

        # Big gap in the middle
        keys = [
            {"timestamp_ms": 0.0},
            {"timestamp_ms": 100.0},
            {"timestamp_ms": 500_000.0},  # 500s gap = idle
            {"timestamp_ms": 500_100.0},
        ]
        active, idle = _compute_active_idle(keys, [])
        assert active == 200.0  # 100 + 100
        assert idle == 499_900.0

    def test_active_idle_combined(self) -> None:
        from keylog.analysis.habits import _compute_active_idle

        # Keyboard and mouse events interleaved
        keys = [{"timestamp_ms": 0.0}, {"timestamp_ms": 200.0}]
        mouse = [{"timestamp_ms": 100.0}, {"timestamp_ms": 300.0}]
        active, idle = _compute_active_idle(keys, mouse)
        assert active == 300.0
        assert idle == 0.0

    def test_active_idle_empty(self) -> None:
        from keylog.analysis.habits import _compute_active_idle
        active, idle = _compute_active_idle([], [])
        assert active == 0.0
        assert idle == 0.0

    def test_compute_day_summary(self, db_with_mouse: Database) -> None:
        from keylog.analysis.habits import compute_day_summary

        summary = compute_day_summary(db_with_mouse, 0.0, 10000.0, "2026-03-29")
        assert summary.date == "2026-03-29"
        assert summary.keystrokes == 40  # 20 + 20
        assert summary.mouse_clicks == 9
        assert summary.mouse_scrolls == 30
        assert summary.mouse_distance_px > 0
        assert summary.window_switches == 2  # 3 segments = 2 switches

    def test_compute_day_summary_has_apps(self, db_with_mouse: Database) -> None:
        from keylog.analysis.habits import compute_day_summary

        summary = compute_day_summary(db_with_mouse, 0.0, 10000.0, "2026-03-29")
        app_names = {a.process_name for a in summary.top_apps}
        assert "code.exe" in app_names
        assert "chrome.exe" in app_names

    def test_compute_day_summary_app_keystrokes(self, db_with_mouse: Database) -> None:
        from keylog.analysis.habits import compute_day_summary

        summary = compute_day_summary(db_with_mouse, 0.0, 10000.0, "2026-03-29")
        code_app = next(a for a in summary.top_apps if a.process_name == "code.exe")
        chrome_app = next(a for a in summary.top_apps if a.process_name == "chrome.exe")
        # All keystrokes were in code.exe segments
        assert code_app.keystrokes == 40
        assert chrome_app.keystrokes == 0

    def test_compute_day_summary_empty(self, tmp_db: Database) -> None:
        from keylog.analysis.habits import compute_day_summary

        summary = compute_day_summary(tmp_db, 0.0, 10000.0, "2026-03-29")
        assert summary.keystrokes == 0
        assert summary.mouse_clicks == 0

    def test_habit_report_empty(self, tmp_db: Database) -> None:
        from keylog.analysis.habits import compute_habit_report

        report = compute_habit_report(tmp_db, days=7)
        assert report.days == []
        assert report.total_keystrokes == 0

    def test_habit_report_with_data(self, db_with_mouse: Database) -> None:
        from keylog.analysis.habits import compute_habit_report

        # Use a wide time range to capture our test data
        report = compute_habit_report(db_with_mouse, days=1, since_ms=0.0)
        assert report.total_keystrokes == 40
        assert report.total_clicks == 9
        assert report.total_scrolls == 30
        assert report.total_distance_px > 0


# ---------------------------------------------------------------------------
# Habits report display
# ---------------------------------------------------------------------------

class TestHabitsReport:
    def test_print_empty(self, tmp_db: Database) -> None:
        from rich.console import Console
        from keylog.display.habits_report import print_habits_report

        con = Console(file=open("/dev/null", "w"))
        print_habits_report(tmp_db, console=con, days=7)

    def test_print_with_data(self, db_with_mouse: Database) -> None:
        from io import StringIO
        from rich.console import Console
        from keylog.analysis.habits import compute_habit_report
        from keylog.display.habits_report import print_habits_report

        # Verify data exists with explicit since_ms
        report = compute_habit_report(db_with_mouse, days=1, since_ms=0.0)
        assert report.total_keystrokes > 0

        buf = StringIO()
        con = Console(file=buf, width=120)
        # print_habits_report uses time.time(), so test data at low timestamps won't show
        # Just verify it doesn't crash
        print_habits_report(db_with_mouse, console=con, days=365)
