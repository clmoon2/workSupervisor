"""Tests for bigram and trigram analysis."""
from __future__ import annotations

import pytest

from keylog.analysis.bigrams import (
    BigramMetrics,
    compute_bigram_metrics,
    compute_trigram_metrics,
)
from keylog.capture.events import EventType, KeyEvent
from keylog.storage.database import Database


class TestBigramMetrics:
    def test_transition_type_same_finger(self) -> None:
        # 'e' and 'd' are both left middle finger
        b = BigramMetrics("e", "d", 10, 200.0, 190.0, 300.0, 40.0)
        assert b.same_finger is True
        assert b.transition_type == "same-finger"

    def test_transition_type_same_hand(self) -> None:
        # 'e' (left middle) and 'r' (left index)
        b = BigramMetrics("e", "r", 10, 150.0, 140.0, 200.0, 30.0)
        assert b.same_finger is False
        assert b.same_hand is True
        assert b.transition_type == "same-hand"

    def test_transition_type_alternating(self) -> None:
        # 'a' (left pinky) and 'j' (right index)
        b = BigramMetrics("a", "j", 10, 100.0, 95.0, 150.0, 20.0)
        assert b.same_finger is False
        assert b.same_hand is False
        assert b.transition_type == "alternating"

    def test_pair_property(self) -> None:
        b = BigramMetrics("t", "h", 10, 100.0, 95.0, 150.0, 20.0)
        assert b.pair == "th"

    def test_to_dict(self) -> None:
        b = BigramMetrics("t", "h", 10, 123.456, 120.0, 200.0, 25.789)
        d = b.to_dict()
        assert d["key_from"] == "t"
        assert d["key_to"] == "h"
        assert d["avg_latency_ms"] == 123.5


class TestComputeBigramMetrics:
    def test_empty_db(self, tmp_db: Database) -> None:
        assert compute_bigram_metrics(tmp_db) == []

    def test_with_data(self, populated_db: Database) -> None:
        result = compute_bigram_metrics(populated_db, min_samples=1)
        assert len(result) > 0
        # Sorted slowest first
        medians = [b.median_latency_ms for b in result]
        assert medians == sorted(medians, reverse=True)

    def test_excludes_backspace_pairs(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = []
        t = 1000.0
        for _ in range(10):
            events.append(KeyEvent("a", 65, EventType.PRESS, t, sid))
            t += 100
            events.append(KeyEvent("backspace", 8, EventType.PRESS, t, sid))
            t += 100

        tmp_db.insert_events_batch(events)
        result = compute_bigram_metrics(tmp_db, min_samples=1)
        pairs = [b.pair for b in result]
        # Should not have any pairs involving backspace
        for p in pairs:
            assert "backspace" not in p

    def test_min_samples(self, tmp_db: Database) -> None:
        sid = tmp_db.start_session()
        events = [
            KeyEvent("a", 65, EventType.PRESS, 1000.0, sid),
            KeyEvent("b", 66, EventType.PRESS, 1100.0, sid),
        ]
        tmp_db.insert_events_batch(events)
        # Only 1 sample, min_samples=5 should filter it out
        assert compute_bigram_metrics(tmp_db, min_samples=5) == []

    def test_large_dataset(self, large_db: Database) -> None:
        result = compute_bigram_metrics(large_db)
        assert len(result) > 20


class TestComputeTrigramMetrics:
    def test_empty_db(self, tmp_db: Database) -> None:
        assert compute_trigram_metrics(tmp_db) == []

    def test_with_data(self, populated_db: Database) -> None:
        result = compute_trigram_metrics(populated_db, min_samples=1)
        # May or may not have trigrams depending on data
        for tri in result:
            assert len(tri.keys) == 3
            assert tri.avg_latency_ms > 0

    def test_large_dataset(self, large_db: Database) -> None:
        result = compute_trigram_metrics(large_db, min_samples=3)
        assert len(result) > 0
        # Sorted slowest first
        latencies = [t.avg_latency_ms for t in result]
        assert latencies == sorted(latencies, reverse=True)
