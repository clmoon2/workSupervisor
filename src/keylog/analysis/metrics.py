"""Per-key metric computation from raw keystroke data."""
from __future__ import annotations

import statistics
from dataclasses import dataclass

from keylog.capture.events import MODIFIER_KEYS, SPECIAL_KEYS
from keylog.storage.database import Database

# Latency bounds -- outside this range we ignore the gap
MAX_GAP_MS = 2000.0  # >2s = thinking, not typing
MIN_GAP_MS = 10.0    # <10ms = key repeat or buffer artifact

# Keys to skip in analysis
SKIP_KEYS = MODIFIER_KEYS | {"escape", "tab", "up", "down", "left", "right",
                              "home", "end", "page_up", "page_down",
                              "insert", "delete"} | {
    f"f{i}" for i in range(1, 13)
}


@dataclass(slots=True)
class KeyMetrics:
    key: str
    count: int
    avg_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    std_dev_ms: float
    error_rate: float  # 0.0 -- 1.0

    @property
    def consistency(self) -> float:
        """Coefficient of variation. Lower = more consistent."""
        if self.median_latency_ms == 0:
            return 0.0
        return self.std_dev_ms / self.median_latency_ms

    @property
    def speed_score(self) -> float:
        """Chars per second implied by median latency."""
        if self.median_latency_ms == 0:
            return 0.0
        return 1000.0 / self.median_latency_ms

    @property
    def overall_score(self) -> float:
        """Composite quality score. Higher = better."""
        speed = self.speed_score
        accuracy = 1.0 - self.error_rate
        consist = max(0.0, 1.0 - self.consistency)
        return speed * accuracy * consist

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "count": self.count,
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "median_latency_ms": round(self.median_latency_ms, 1),
            "p95_latency_ms": round(self.p95_latency_ms, 1),
            "std_dev_ms": round(self.std_dev_ms, 1),
            "error_rate": round(self.error_rate, 4),
        }


def _get_events(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    typing_only: bool = False,
) -> list[dict]:
    """Fetch press events, optionally filtered to typing windows only."""
    if typing_only:
        return db.get_press_events_typing_only(session_id=session_id, since_ms=since_ms)
    return db.get_press_events(session_id=session_id, since_ms=since_ms)


def compute_key_metrics(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    min_samples: int = 5,
    typing_only: bool = False,
) -> list[KeyMetrics]:
    """Compute per-key speed/accuracy/consistency metrics.

    Returns list sorted by overall_score ascending (worst keys first).
    """
    events = _get_events(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    if not events:
        return []

    key_latencies: dict[str, list[float]] = {}
    key_errors: dict[str, int] = {}
    key_counts: dict[str, int] = {}

    prev = None
    for ev in events:
        key = ev["key"]

        if key in SKIP_KEYS:
            prev = ev
            continue

        key_counts[key] = key_counts.get(key, 0) + 1

        # Compute latency from previous non-modifier keypress
        if prev is not None and prev["key"] not in SKIP_KEYS:
            gap = ev["timestamp_ms"] - prev["timestamp_ms"]
            if MIN_GAP_MS < gap < MAX_GAP_MS:
                key_latencies.setdefault(key, []).append(gap)

        # Error: if this is backspace, blame the previous key
        if key == "backspace" and prev is not None:
            pk = prev["key"]
            if pk not in SKIP_KEYS and pk != "backspace":
                key_errors[pk] = key_errors.get(pk, 0) + 1

        prev = ev

    results: list[KeyMetrics] = []
    for key, count in key_counts.items():
        if key == "backspace" or key in SKIP_KEYS:
            continue
        latencies = key_latencies.get(key, [])
        if len(latencies) < min_samples:
            continue

        s = sorted(latencies)
        p95_idx = min(int(len(s) * 0.95), len(s) - 1)

        results.append(KeyMetrics(
            key=key,
            count=count,
            avg_latency_ms=statistics.mean(latencies),
            median_latency_ms=statistics.median(latencies),
            p95_latency_ms=s[p95_idx],
            std_dev_ms=statistics.stdev(latencies) if len(latencies) > 1 else 0.0,
            error_rate=key_errors.get(key, 0) / count if count > 0 else 0.0,
        ))

    results.sort(key=lambda m: m.overall_score)
    return results


def compute_wpm(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    typing_only: bool = False,
) -> float:
    """Estimate words-per-minute from keystroke data.

    Uses the standard 5-chars-per-word convention and only counts
    time ranges where the typist is actively typing (gaps < MAX_GAP_MS).
    """
    events = _get_events(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    if len(events) < 2:
        return 0.0

    active_time_ms = 0.0
    char_count = 0

    prev = None
    for ev in events:
        if ev["key"] in SKIP_KEYS:
            prev = ev
            continue
        char_count += 1
        if prev is not None:
            gap = ev["timestamp_ms"] - prev["timestamp_ms"]
            if MIN_GAP_MS < gap < MAX_GAP_MS:
                active_time_ms += gap
        prev = ev

    if active_time_ms == 0:
        return 0.0

    words = char_count / 5.0
    minutes = active_time_ms / 60_000.0
    return words / minutes


def compute_accuracy(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    typing_only: bool = False,
) -> float:
    """Overall accuracy as percentage (0--100)."""
    events = _get_events(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    total = 0
    backspaces = 0
    for ev in events:
        if ev["key"] in SKIP_KEYS:
            continue
        total += 1
        if ev["key"] == "backspace":
            backspaces += 1
    if total == 0:
        return 100.0
    return (1 - backspaces / total) * 100
