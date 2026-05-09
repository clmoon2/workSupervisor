"""Tests for error pattern detection."""
from __future__ import annotations

from keylog.analysis.errors import analyze_errors, find_hesitations
from keylog.capture.events import EventType, KeyEvent
from keylog.storage.database import Database


class TestAnalyzeErrors:
    def test_empty_db(self, tmp_db: Database) -> None:
        result = analyze_errors(tmp_db)
        assert result.total_keystrokes == 0
        assert result.total_backspaces == 0
        assert result.backspace_rate == 0.0

    def test_no_errors(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 1200.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = analyze_errors(tmp_db)
        assert result.total_backspaces == 0
        assert result.backspace_rate == 0.0
        assert len(result.bursts) == 0

    def test_single_backspace(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1200.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 1300.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = analyze_errors(tmp_db)
        assert result.total_backspaces == 1
        assert len(result.bursts) == 1
        assert result.bursts[0].length == 1

    def test_burst_detection(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 1200.0, sid),
            # 3 consecutive backspaces = burst of 3
            KeyEvent("backspace", 8, EventType.PRESS, 1300.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1400.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1500.0, sid),
            KeyEvent("d", 68, EventType.PRESS, 1600.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = analyze_errors(tmp_db)
        assert result.total_backspaces == 3
        assert len(result.bursts) == 1
        assert result.bursts[0].length == 3
        assert result.max_burst_length == 3

    def test_multiple_bursts(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1100.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1200.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 1300.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1400.0, sid),
            KeyEvent("backspace", 8, EventType.PRESS, 1500.0, sid),
            KeyEvent("d", 68, EventType.PRESS, 1600.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = analyze_errors(tmp_db)
        assert len(result.bursts) == 2
        assert result.bursts[0].length == 1
        assert result.bursts[1].length == 2

    def test_worst_keys(self, populated_db: Database) -> None:
        result = analyze_errors(populated_db)
        # Should have error data from the fixture's deliberate errors
        assert len(result.worst_keys) > 0
        # Sorted descending by error rate
        rates = [r for _, r in result.worst_keys]
        assert rates == sorted(rates, reverse=True)

    def test_large_dataset(self, large_db: Database) -> None:
        result = analyze_errors(large_db)
        assert result.total_keystrokes > 0
        assert result.backspace_rate >= 0
        assert result.backspace_rate <= 1.0


class TestFindHesitations:
    def test_empty_db(self, tmp_db: Database) -> None:
        assert find_hesitations(tmp_db) == []

    def test_no_hesitations(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
            KeyEvent("c", 67, EventType.PRESS, 1200.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        # 100ms gaps, well below 500ms threshold
        assert find_hesitations(tmp_db) == []

    def test_detects_hesitation(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
            # 800ms gap -- hesitation
            KeyEvent("c", 67, EventType.PRESS, 1900.0, sid),
            KeyEvent("d", 68, EventType.PRESS, 2000.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = find_hesitations(tmp_db, threshold_ms=500.0)
        assert len(result) == 1
        assert result[0]["before_key"] == "b"
        assert result[0]["after_key"] == "c"
        assert result[0]["gap_ms"] == 800.0

    def test_ignores_word_boundaries(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("space", 32, EventType.PRESS, 1100.0, sid),
            # 800ms gap after space -- this is a word boundary, not hesitation
            KeyEvent("b", 66, EventType.PRESS, 1900.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = find_hesitations(tmp_db, threshold_ms=500.0)
        assert len(result) == 0

    def test_custom_threshold(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1300.0, sid),  # 300ms gap
        ]
        tmp_db.insert_events_batch(events)
        assert find_hesitations(tmp_db, threshold_ms=200.0) != []
        assert find_hesitations(tmp_db, threshold_ms=500.0) == []
