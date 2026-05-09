"""Tests for per-key metric computation."""
from __future__ import annotations

import pytest

from keylog.analysis.metrics import (
    KeyMetrics,
    compute_accuracy,
    compute_key_metrics,
    compute_wpm,
)
from keylog.storage.database import Database


class TestKeyMetrics:
    def test_consistency(self) -> None:
        m = KeyMetrics("a", 100, 150.0, 140.0, 250.0, 30.0, 0.02)
        assert m.consistency == pytest.approx(30.0 / 140.0, rel=1e-3)

    def test_speed_score(self) -> None:
        m = KeyMetrics("a", 100, 150.0, 100.0, 250.0, 30.0, 0.0)
        assert m.speed_score == pytest.approx(10.0, rel=1e-3)

    def test_overall_score_perfect(self) -> None:
        m = KeyMetrics("a", 100, 100.0, 100.0, 100.0, 0.0, 0.0)
        # speed=10, accuracy=1.0, consistency=1.0
        assert m.overall_score == pytest.approx(10.0)

    def test_overall_score_with_errors(self) -> None:
        m = KeyMetrics("a", 100, 100.0, 100.0, 100.0, 0.0, 0.5)
        # 50% error rate should halve the score
        assert m.overall_score == pytest.approx(5.0)

    def test_zero_latency(self) -> None:
        m = KeyMetrics("a", 100, 0.0, 0.0, 0.0, 0.0, 0.0)
        assert m.consistency == 0.0
        assert m.speed_score == 0.0
        assert m.overall_score == 0.0

    def test_to_dict(self) -> None:
        m = KeyMetrics("a", 50, 123.456, 120.0, 200.0, 25.123, 0.0312)
        d = m.to_dict()
        assert d["key"] == "a"
        assert d["count"] == 50
        assert d["avg_latency_ms"] == 123.5  # rounded
        assert d["error_rate"] == 0.0312


class TestComputeKeyMetrics:
    def test_empty_db(self, tmp_db: Database) -> None:
        result = compute_key_metrics(tmp_db)
        assert result == []

    def test_with_data(self, populated_db: Database) -> None:
        result = compute_key_metrics(populated_db, min_samples=1)
        assert len(result) > 0
        # Should be sorted by score ascending (worst first)
        scores = [m.overall_score for m in result]
        assert scores == sorted(scores)

    def test_excludes_modifiers(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        from keylog.capture.events import EventType, KeyEvent
        events = [
            KeyEvent("shift", None, EventType.PRESS, 1000.0, sid),
            KeyEvent("a", 65, EventType.PRESS, 1100.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1200.0, sid),
        ]
        # Add more samples to pass min_samples
        t = 1300.0
        for _ in range(10):
            events.append(KeyEvent("a", 65, EventType.PRESS, t, sid))
            t += 120
            events.append(KeyEvent("b", 66, EventType.PRESS, t, sid))
            t += 120

        tmp_db.insert_events_batch(events)
        result = compute_key_metrics(tmp_db, min_samples=1)
        keys = [m.key for m in result]
        assert "shift" not in keys

    def test_error_rate_detection(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        from keylog.capture.events import EventType, KeyEvent
        # Type 'a' 10 times, then backspace after half of them
        events = []
        t = 1000.0
        for i in range(20):
            events.append(KeyEvent("a", 65, EventType.PRESS, t, sid))
            t += 120
            if i % 2 == 0:
                events.append(KeyEvent("backspace", 8, EventType.PRESS, t, sid))
                t += 100

        tmp_db.insert_events_batch(events)
        result = compute_key_metrics(tmp_db, min_samples=1)
        a_metrics = [m for m in result if m.key == "a"]
        assert len(a_metrics) == 1
        assert a_metrics[0].error_rate > 0

    def test_min_samples_filter(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        from keylog.capture.events import EventType, KeyEvent
        # Only 2 samples of 'z'
        events = [
            KeyEvent("z", 90, EventType.PRESS, 1000.0, sid),
            KeyEvent("a", 65, EventType.PRESS, 1100.0, sid),
            KeyEvent("z", 90, EventType.PRESS, 1200.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        result = compute_key_metrics(tmp_db, min_samples=5)
        keys = [m.key for m in result]
        assert "z" not in keys

    def test_large_dataset(self, large_db: Database) -> None:
        result = compute_key_metrics(large_db, min_samples=5)
        assert len(result) > 10  # should have many keys
        for m in result:
            assert m.avg_latency_ms > 0
            assert m.count > 0


class TestComputeWpm:
    def test_empty_db(self, tmp_db: Database) -> None:
        assert compute_wpm(tmp_db) == 0.0

    def test_with_data(self, populated_db: Database) -> None:
        wpm = compute_wpm(populated_db)
        # "the quick brown fox..." at 80-200ms per key ~= 60-150 WPM
        assert 30 < wpm < 200

    def test_large_dataset(self, large_db: Database) -> None:
        wpm = compute_wpm(large_db)
        assert wpm > 0


class TestComputeAccuracy:
    def test_empty_db(self, tmp_db: Database) -> None:
        assert compute_accuracy(tmp_db) == 100.0

    def test_perfect_accuracy(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        from keylog.capture.events import EventType, KeyEvent
        events = [KeyEvent("a", 65, EventType.PRESS, t * 100, sid) for t in range(10)]
        tmp_db.insert_events_batch(events)
        assert compute_accuracy(tmp_db) == 100.0

    def test_with_errors(self, populated_db: Database) -> None:
        acc = compute_accuracy(populated_db)
        assert 80 < acc < 100  # should have some errors from fixture
