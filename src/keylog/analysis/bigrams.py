"""Bigram and trigram speed analysis."""
from __future__ import annotations

import statistics
from dataclasses import dataclass

from keylog.analysis.fingers import get_finger, is_same_finger, is_same_hand
from keylog.analysis.metrics import MAX_GAP_MS, MIN_GAP_MS, SKIP_KEYS
from keylog.storage.database import Database


@dataclass(slots=True)
class BigramMetrics:
    key_from: str
    key_to: str
    count: int
    avg_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    std_dev_ms: float

    @property
    def pair(self) -> str:
        return f"{self.key_from}{self.key_to}"

    @property
    def same_finger(self) -> bool:
        return is_same_finger(self.key_from, self.key_to)

    @property
    def same_hand(self) -> bool:
        return is_same_hand(self.key_from, self.key_to)

    @property
    def transition_type(self) -> str:
        if self.same_finger:
            return "same-finger"
        if self.same_hand:
            return "same-hand"
        return "alternating"

    def to_dict(self) -> dict:
        return {
            "key_from": self.key_from,
            "key_to": self.key_to,
            "count": self.count,
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "median_latency_ms": round(self.median_latency_ms, 1),
            "p95_latency_ms": round(self.p95_latency_ms, 1),
            "std_dev_ms": round(self.std_dev_ms, 1),
        }


def compute_bigram_metrics(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    min_samples: int = 5,
    typing_only: bool = False,
) -> list[BigramMetrics]:
    """Compute speed metrics for every observed key pair.

    Returns list sorted by median_latency_ms descending (slowest first).
    """
    from keylog.analysis.metrics import _get_events
    events = _get_events(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    if len(events) < 2:
        return []

    bigram_latencies: dict[tuple[str, str], list[float]] = {}

    prev = None
    for ev in events:
        key = ev["key"]
        if key in SKIP_KEYS:
            prev = ev
            continue

        if prev is not None and prev["key"] not in SKIP_KEYS:
            gap = ev["timestamp_ms"] - prev["timestamp_ms"]
            if MIN_GAP_MS < gap < MAX_GAP_MS:
                pair = (prev["key"], key)
                bigram_latencies.setdefault(pair, []).append(gap)

        prev = ev

    results: list[BigramMetrics] = []
    for (kf, kt), latencies in bigram_latencies.items():
        if len(latencies) < min_samples:
            continue
        if kf == "backspace" or kt == "backspace":
            continue

        s = sorted(latencies)
        p95_idx = min(int(len(s) * 0.95), len(s) - 1)

        results.append(BigramMetrics(
            key_from=kf,
            key_to=kt,
            count=len(latencies),
            avg_latency_ms=statistics.mean(latencies),
            median_latency_ms=statistics.median(latencies),
            p95_latency_ms=s[p95_idx],
            std_dev_ms=statistics.stdev(latencies) if len(latencies) > 1 else 0.0,
        ))

    results.sort(key=lambda b: b.median_latency_ms, reverse=True)
    return results


@dataclass(slots=True)
class TrigramMetrics:
    keys: tuple[str, str, str]
    count: int
    avg_latency_ms: float  # total time across the three keys


def compute_trigram_metrics(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    min_samples: int = 5,
) -> list[TrigramMetrics]:
    """Compute trigram (three-key sequence) speed metrics."""
    events = db.get_press_events(session_id=session_id, since_ms=since_ms)
    if len(events) < 3:
        return []

    # Filter to typeable keys
    filtered = [e for e in events if e["key"] not in SKIP_KEYS and e["key"] != "backspace"]

    trigram_latencies: dict[tuple[str, str, str], list[float]] = {}

    for i in range(len(filtered) - 2):
        a, b, c = filtered[i], filtered[i + 1], filtered[i + 2]
        gap_ab = b["timestamp_ms"] - a["timestamp_ms"]
        gap_bc = c["timestamp_ms"] - b["timestamp_ms"]

        if not (MIN_GAP_MS < gap_ab < MAX_GAP_MS and MIN_GAP_MS < gap_bc < MAX_GAP_MS):
            continue

        tri = (a["key"], b["key"], c["key"])
        trigram_latencies.setdefault(tri, []).append(gap_ab + gap_bc)

    results: list[TrigramMetrics] = []
    for keys, latencies in trigram_latencies.items():
        if len(latencies) < min_samples:
            continue
        results.append(TrigramMetrics(
            keys=keys,
            count=len(latencies),
            avg_latency_ms=statistics.mean(latencies),
        ))

    results.sort(key=lambda t: t.avg_latency_ms, reverse=True)
    return results
