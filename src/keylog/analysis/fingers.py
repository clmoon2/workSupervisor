"""QWERTY finger and hand mapping for ergonomic analysis."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Finger(IntEnum):
    L_PINKY = 0
    L_RING = 1
    L_MIDDLE = 2
    L_INDEX = 3
    R_INDEX = 4
    R_MIDDLE = 5
    R_RING = 6
    R_PINKY = 7
    THUMB = 8  # space


FINGER_NAMES = {
    Finger.L_PINKY: "L.Pinky",
    Finger.L_RING: "L.Ring",
    Finger.L_MIDDLE: "L.Mid",
    Finger.L_INDEX: "L.Index",
    Finger.R_INDEX: "R.Index",
    Finger.R_MIDDLE: "R.Mid",
    Finger.R_RING: "R.Ring",
    Finger.R_PINKY: "R.Pinky",
    Finger.THUMB: "Thumb",
}

# Standard QWERTY touch-typing finger assignments
FINGER_MAP: dict[str, Finger] = {
    # Left pinky
    "`": Finger.L_PINKY, "1": Finger.L_PINKY,
    "q": Finger.L_PINKY, "a": Finger.L_PINKY, "z": Finger.L_PINKY,
    # Left ring
    "2": Finger.L_RING, "w": Finger.L_RING, "s": Finger.L_RING, "x": Finger.L_RING,
    # Left middle
    "3": Finger.L_MIDDLE, "e": Finger.L_MIDDLE, "d": Finger.L_MIDDLE, "c": Finger.L_MIDDLE,
    # Left index
    "4": Finger.L_INDEX, "5": Finger.L_INDEX,
    "r": Finger.L_INDEX, "t": Finger.L_INDEX,
    "f": Finger.L_INDEX, "g": Finger.L_INDEX,
    "v": Finger.L_INDEX, "b": Finger.L_INDEX,
    # Right index
    "6": Finger.R_INDEX, "7": Finger.R_INDEX,
    "y": Finger.R_INDEX, "u": Finger.R_INDEX,
    "h": Finger.R_INDEX, "j": Finger.R_INDEX,
    "n": Finger.R_INDEX, "m": Finger.R_INDEX,
    # Right middle
    "8": Finger.R_MIDDLE, "i": Finger.R_MIDDLE,
    "k": Finger.R_MIDDLE, ",": Finger.R_MIDDLE,
    # Right ring
    "9": Finger.R_RING, "o": Finger.R_RING,
    "l": Finger.R_RING, ".": Finger.R_RING,
    # Right pinky
    "0": Finger.R_PINKY, "-": Finger.R_PINKY, "=": Finger.R_PINKY,
    "p": Finger.R_PINKY, "[": Finger.R_PINKY, "]": Finger.R_PINKY, "\\": Finger.R_PINKY,
    ";": Finger.R_PINKY, "'": Finger.R_PINKY, "/": Finger.R_PINKY,
    "backspace": Finger.R_PINKY, "enter": Finger.R_PINKY,
    # Thumb
    "space": Finger.THUMB,
}


def get_finger(key: str) -> Finger | None:
    return FINGER_MAP.get(key)


def get_hand(key: str) -> str | None:
    finger = get_finger(key)
    if finger is None:
        return None
    if finger == Finger.THUMB:
        return "thumb"
    return "left" if finger <= Finger.L_INDEX else "right"


def is_same_finger(key_a: str, key_b: str) -> bool:
    fa, fb = get_finger(key_a), get_finger(key_b)
    if fa is None or fb is None:
        return False
    return fa == fb


def is_same_hand(key_a: str, key_b: str) -> bool:
    ha, hb = get_hand(key_a), get_hand(key_b)
    if ha is None or hb is None:
        return False
    return ha == hb


@dataclass(slots=True)
class FingerStats:
    finger: Finger
    name: str
    total_presses: int
    load_pct: float  # percentage of total keystrokes
    avg_latency_ms: float
    error_rate: float


def compute_finger_stats(
    key_metrics: list[dict],
    total_presses: int,
) -> list[FingerStats]:
    """Aggregate per-key metrics into per-finger stats."""
    finger_data: dict[Finger, dict] = {}

    for km in key_metrics:
        finger = get_finger(km["key"])
        if finger is None:
            continue

        if finger not in finger_data:
            finger_data[finger] = {
                "count": 0,
                "weighted_latency": 0.0,
                "weighted_errors": 0.0,
            }

        fd = finger_data[finger]
        fd["count"] += km["count"]
        fd["weighted_latency"] += km["avg_latency_ms"] * km["count"]
        fd["weighted_errors"] += km["error_rate"] * km["count"]

    results = []
    for finger, fd in sorted(finger_data.items(), key=lambda x: x[0].value):
        count = fd["count"]
        if count == 0:
            continue
        results.append(FingerStats(
            finger=finger,
            name=FINGER_NAMES[finger],
            total_presses=count,
            load_pct=(count / total_presses * 100) if total_presses > 0 else 0,
            avg_latency_ms=fd["weighted_latency"] / count,
            error_rate=fd["weighted_errors"] / count,
        ))

    return results
