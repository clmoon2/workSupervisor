from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum


class EventType(Enum):
    PRESS = "press"
    RELEASE = "release"


MODIFIER_KEYS = frozenset({
    "shift", "shift_r", "ctrl_l", "ctrl_r",
    "alt_l", "alt_r", "cmd", "cmd_r",
    "caps_lock", "num_lock", "scroll_lock",
})

SPECIAL_KEYS = frozenset({
    "space", "enter", "backspace", "tab", "escape",
    "up", "down", "left", "right",
    "home", "end", "page_up", "page_down",
    "insert", "delete", "f1", "f2", "f3", "f4",
    "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
})


@dataclass(frozen=True, slots=True)
class KeyEvent:
    key: str
    key_code: int | None
    event_type: EventType
    timestamp_ms: float
    session_id: int = 0

    @staticmethod
    def now_ms() -> float:
        return time.time() * 1000

    @property
    def is_press(self) -> bool:
        return self.event_type == EventType.PRESS

    @property
    def is_release(self) -> bool:
        return self.event_type == EventType.RELEASE

    @property
    def is_modifier(self) -> bool:
        return self.key in MODIFIER_KEYS

    @property
    def is_backspace(self) -> bool:
        return self.key == "backspace"

    @property
    def is_printable(self) -> bool:
        return self.key not in MODIFIER_KEYS and self.key not in SPECIAL_KEYS


class MouseEventType(Enum):
    CLICK = "click"
    SCROLL = "scroll"
    MOVE_SAMPLE = "move_sample"


@dataclass(frozen=True, slots=True)
class MouseEvent:
    event_type: MouseEventType
    x: int
    y: int
    button: str | None = None       # "left", "right", "middle"
    pressed: bool | None = None      # True=press, False=release (clicks only)
    scroll_dx: int = 0
    scroll_dy: int = 0
    timestamp_ms: float = 0.0
    session_id: int = 0

    @staticmethod
    def now_ms() -> float:
        return time.time() * 1000
