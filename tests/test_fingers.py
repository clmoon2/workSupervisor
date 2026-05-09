"""Tests for finger mapping and ergonomic analysis."""
from __future__ import annotations

from keylog.analysis.fingers import (
    FINGER_MAP,
    FINGER_NAMES,
    Finger,
    FingerStats,
    compute_finger_stats,
    get_finger,
    get_hand,
    is_same_finger,
    is_same_hand,
)


class TestFingerMapping:
    def test_home_row_left(self) -> None:
        assert get_finger("a") == Finger.L_PINKY
        assert get_finger("s") == Finger.L_RING
        assert get_finger("d") == Finger.L_MIDDLE
        assert get_finger("f") == Finger.L_INDEX

    def test_home_row_right(self) -> None:
        assert get_finger("j") == Finger.R_INDEX
        assert get_finger("k") == Finger.R_MIDDLE
        assert get_finger("l") == Finger.R_RING
        assert get_finger(";") == Finger.R_PINKY

    def test_all_letters_mapped(self) -> None:
        for c in "abcdefghijklmnopqrstuvwxyz":
            assert get_finger(c) is not None, f"'{c}' not in FINGER_MAP"

    def test_numbers_mapped(self) -> None:
        for c in "0123456789":
            assert get_finger(c) is not None, f"'{c}' not in FINGER_MAP"

    def test_space_is_thumb(self) -> None:
        assert get_finger("space") == Finger.THUMB

    def test_unknown_key(self) -> None:
        assert get_finger("f13") is None
        assert get_finger("unknown") is None


class TestHandDetection:
    def test_left_hand(self) -> None:
        for key in "qwertasdfgzxcvb":
            assert get_hand(key) == "left", f"'{key}' should be left hand"

    def test_right_hand(self) -> None:
        for key in "yuiophjklnm":
            assert get_hand(key) == "right", f"'{key}' should be right hand"

    def test_thumb(self) -> None:
        assert get_hand("space") == "thumb"

    def test_unknown(self) -> None:
        assert get_hand("unknown") is None


class TestSameFingerSameHand:
    def test_same_finger(self) -> None:
        # 'e' and 'd' are both left middle
        assert is_same_finger("e", "d") is True
        # 'e' and 'c' are both left middle
        assert is_same_finger("e", "c") is True

    def test_different_finger_same_hand(self) -> None:
        # 'a' (left pinky) and 's' (left ring)
        assert is_same_finger("a", "s") is False
        assert is_same_hand("a", "s") is True

    def test_different_hand(self) -> None:
        assert is_same_finger("a", "j") is False
        assert is_same_hand("a", "j") is False

    def test_unknown_key(self) -> None:
        assert is_same_finger("a", "unknown") is False
        assert is_same_hand("a", "unknown") is False


class TestFingerNames:
    def test_all_fingers_named(self) -> None:
        for finger in Finger:
            assert finger in FINGER_NAMES


class TestComputeFingerStats:
    def test_empty_data(self) -> None:
        assert compute_finger_stats([], 0) == []

    def test_basic_stats(self) -> None:
        key_metrics = [
            {"key": "a", "count": 50, "avg_latency_ms": 120.0, "error_rate": 0.02},
            {"key": "s", "count": 40, "avg_latency_ms": 110.0, "error_rate": 0.01},
            {"key": "j", "count": 45, "avg_latency_ms": 100.0, "error_rate": 0.03},
        ]
        total = 135

        result = compute_finger_stats(key_metrics, total)
        assert len(result) > 0

        # Check that load percentages roughly sum to 100%
        total_load = sum(f.load_pct for f in result)
        assert abs(total_load - 100.0) < 0.1

    def test_finger_load_distribution(self) -> None:
        # Only left pinky keys
        key_metrics = [
            {"key": "a", "count": 100, "avg_latency_ms": 120.0, "error_rate": 0.0},
            {"key": "q", "count": 50, "avg_latency_ms": 150.0, "error_rate": 0.0},
        ]
        result = compute_finger_stats(key_metrics, 150)
        assert len(result) == 1
        assert result[0].finger == Finger.L_PINKY
        assert result[0].load_pct == 100.0

    def test_unknown_keys_skipped(self) -> None:
        key_metrics = [
            {"key": "unknown_key", "count": 50, "avg_latency_ms": 120.0, "error_rate": 0.0},
        ]
        result = compute_finger_stats(key_metrics, 50)
        assert result == []
