"""Error pattern detection -- backspace cascades, correction behavior."""
from __future__ import annotations

from dataclasses import dataclass

from keylog.analysis.metrics import SKIP_KEYS
from keylog.storage.database import Database


@dataclass(slots=True)
class ErrorBurst:
    """A sequence of backspaces indicating a correction."""
    timestamp_ms: float
    length: int  # how many backspaces in a row
    preceding_keys: list[str]  # keys typed before the burst


@dataclass(slots=True)
class ErrorSummary:
    total_keystrokes: int
    total_backspaces: int
    backspace_rate: float  # 0--1
    avg_burst_length: float
    max_burst_length: int
    bursts: list[ErrorBurst]
    worst_keys: list[tuple[str, float]]  # (key, error_rate) sorted descending


def analyze_errors(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    typing_only: bool = False,
) -> ErrorSummary:
    """Analyze backspace/correction patterns in keystroke data."""
    from keylog.analysis.metrics import _get_events
    events = _get_events(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)

    total = 0
    backspaces = 0
    bursts: list[ErrorBurst] = []
    current_burst = 0
    preceding: list[str] = []
    burst_start_ts = 0.0

    # Track per-key error counts
    key_counts: dict[str, int] = {}
    key_errors: dict[str, int] = {}

    prev = None
    for ev in events:
        key = ev["key"]
        if key in SKIP_KEYS:
            prev = ev
            continue

        total += 1

        if key == "backspace":
            backspaces += 1
            if current_burst == 0:
                burst_start_ts = ev["timestamp_ms"]
            current_burst += 1

            # Blame the key that was being corrected
            if prev is not None and prev["key"] != "backspace" and prev["key"] not in SKIP_KEYS:
                key_errors[prev["key"]] = key_errors.get(prev["key"], 0) + 1
        else:
            if current_burst > 0:
                bursts.append(ErrorBurst(
                    timestamp_ms=burst_start_ts,
                    length=current_burst,
                    preceding_keys=preceding[-5:],
                ))
                current_burst = 0

            key_counts[key] = key_counts.get(key, 0) + 1
            preceding.append(key)
            if len(preceding) > 20:
                preceding = preceding[-20:]

        prev = ev

    # Final burst
    if current_burst > 0:
        bursts.append(ErrorBurst(
            timestamp_ms=burst_start_ts,
            length=current_burst,
            preceding_keys=preceding[-5:],
        ))

    # Compute per-key error rates
    worst_keys: list[tuple[str, float]] = []
    for key, count in key_counts.items():
        err = key_errors.get(key, 0)
        if count >= 5:
            worst_keys.append((key, err / count))
    worst_keys.sort(key=lambda x: x[1], reverse=True)

    burst_lengths = [b.length for b in bursts]

    return ErrorSummary(
        total_keystrokes=total,
        total_backspaces=backspaces,
        backspace_rate=backspaces / total if total > 0 else 0.0,
        avg_burst_length=(sum(burst_lengths) / len(burst_lengths)) if burst_lengths else 0.0,
        max_burst_length=max(burst_lengths) if burst_lengths else 0,
        bursts=bursts,
        worst_keys=worst_keys[:20],
    )


def find_hesitations(
    db: Database,
    threshold_ms: float = 500.0,
    session_id: int | None = None,
    since_ms: float | None = None,
) -> list[dict]:
    """Find moments where the typist hesitated (long pause mid-typing).

    Returns list of {timestamp_ms, gap_ms, before_key, after_key}.
    Only considers pauses that are NOT at word boundaries (space/enter).
    """
    events = db.get_press_events(session_id=session_id, since_ms=since_ms)

    hesitations: list[dict] = []
    prev = None
    for ev in events:
        key = ev["key"]
        if key in SKIP_KEYS:
            prev = ev
            continue

        if prev is not None and prev["key"] not in SKIP_KEYS:
            gap = ev["timestamp_ms"] - prev["timestamp_ms"]
            # Hesitation: long gap but not a word/line break
            if gap >= threshold_ms and prev["key"] not in ("space", "enter") and key not in ("space", "enter"):
                hesitations.append({
                    "timestamp_ms": ev["timestamp_ms"],
                    "gap_ms": round(gap, 1),
                    "before_key": prev["key"],
                    "after_key": key,
                })
        prev = ev

    return hesitations
