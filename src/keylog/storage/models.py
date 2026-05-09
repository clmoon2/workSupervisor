from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Session:
    id: int
    start_time: str
    end_time: str | None
    total_keystrokes: int
    context: str | None


@dataclass(slots=True)
class KeystrokeRow:
    id: int
    session_id: int
    key: str
    key_code: int | None
    event_type: str
    timestamp_ms: float


@dataclass(slots=True)
class KeyStatRow:
    key: str
    count: int
    avg_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    std_dev_ms: float
    error_rate: float


@dataclass(slots=True)
class BigramStatRow:
    key_from: str
    key_to: str
    count: int
    avg_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    std_dev_ms: float
