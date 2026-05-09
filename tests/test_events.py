"""Tests for KeyEvent dataclass and event classification."""
from __future__ import annotations

from keylog.capture.events import MODIFIER_KEYS, SPECIAL_KEYS, EventType, KeyEvent


class TestKeyEvent:
    def test_creation(self) -> None:
        ev = KeyEvent(key="a", key_code=65, event_type=EventType.PRESS,
                      timestamp_ms=1000.0, session_id=1)
        assert ev.key == "a"
        assert ev.key_code == 65
        assert ev.event_type == EventType.PRESS
        assert ev.timestamp_ms == 1000.0
        assert ev.session_id == 1

    def test_is_press(self) -> None:
        press = KeyEvent("a", 65, EventType.PRESS, 0)
        release = KeyEvent("a", 65, EventType.RELEASE, 0)
        assert press.is_press is True
        assert press.is_release is False
        assert release.is_release is True
        assert release.is_press is False

    def test_is_modifier(self) -> None:
        for mod in ["shift", "ctrl_l", "alt_r", "cmd", "caps_lock"]:
            ev = KeyEvent(mod, None, EventType.PRESS, 0)
            assert ev.is_modifier is True, f"{mod} should be modifier"

        ev = KeyEvent("a", 65, EventType.PRESS, 0)
        assert ev.is_modifier is False

    def test_is_backspace(self) -> None:
        bs = KeyEvent("backspace", 8, EventType.PRESS, 0)
        assert bs.is_backspace is True
        a = KeyEvent("a", 65, EventType.PRESS, 0)
        assert a.is_backspace is False

    def test_is_printable(self) -> None:
        # Letters are printable
        assert KeyEvent("a", 65, EventType.PRESS, 0).is_printable is True
        # Modifiers are not
        assert KeyEvent("shift", None, EventType.PRESS, 0).is_printable is False
        # Special keys are not
        assert KeyEvent("escape", None, EventType.PRESS, 0).is_printable is False
        # Backspace -- not in MODIFIER_KEYS but is in SPECIAL_KEYS? No it's not.
        # Actually backspace IS in SPECIAL_KEYS
        assert KeyEvent("backspace", 8, EventType.PRESS, 0).is_printable is False

    def test_frozen(self) -> None:
        ev = KeyEvent("a", 65, EventType.PRESS, 0)
        try:
            ev.key = "b"  # type: ignore[misc]
            assert False, "Should be frozen"
        except AttributeError:
            pass

    def test_now_ms(self) -> None:
        ts = KeyEvent.now_ms()
        assert isinstance(ts, float)
        assert ts > 0

    def test_default_session_id(self) -> None:
        ev = KeyEvent("a", 65, EventType.PRESS, 0)
        assert ev.session_id == 0

    def test_modifier_keys_complete(self) -> None:
        """All expected modifiers are in the set."""
        for key in ["shift", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r",
                     "cmd", "cmd_r", "caps_lock", "num_lock", "scroll_lock"]:
            assert key in MODIFIER_KEYS

    def test_special_keys_complete(self) -> None:
        for key in ["space", "enter", "backspace", "tab", "escape"]:
            assert key in SPECIAL_KEYS
