"""Keystroke capture using pynput.

Designed to run as a standalone process -- launched by the daemon either as
the current Python interpreter (native Linux/Windows) or as python.exe
(Windows Python from WSL2) for system-wide capture.
"""
from __future__ import annotations

import queue
import signal
import sys
import threading
import time
from pathlib import Path

# When launched by Windows python.exe from WSL2, the keylog package
# won't be on sys.path. Add the src directory so imports resolve.
_src_dir = str(Path(__file__).resolve().parent.parent.parent)
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from pynput import keyboard, mouse

from keylog.capture.events import EventType, KeyEvent, MouseEvent, MouseEventType
from keylog.capture.window import WindowInfo, get_active_window
from keylog.storage.database import Database

# Map pynput button names to clean strings
_BUTTON_NAMES = {
    mouse.Button.left: "left",
    mouse.Button.right: "right",
    mouse.Button.middle: "middle",
}


class KeystrokeListener:
    def __init__(
        self,
        db: Database,
        session_id: int,
        flush_interval: float = 1.0,
        buffer_limit: int = 200,
    ) -> None:
        self.db = db
        self.session_id = session_id
        self.flush_interval = flush_interval
        self.buffer_limit = buffer_limit
        self._queue: queue.Queue[KeyEvent] = queue.Queue()
        self._mouse_queue: queue.Queue[MouseEvent] = queue.Queue()
        self._running = False
        self._listener: keyboard.Listener | None = None
        self._mouse_listener: mouse.Listener | None = None
        self._flush_thread: threading.Thread | None = None
        self._count = 0
        self._current_window: WindowInfo | None = None
        self._current_window_id: int | None = None
        self._last_mouse_pos: tuple[int, int] | None = None
        self._last_mouse_sample_ms: float = 0.0

    # -- key normalization ----------------------------------------------------

    @staticmethod
    def _normalize_key(key: keyboard.Key | keyboard.KeyCode) -> tuple[str, int | None]:
        if isinstance(key, keyboard.KeyCode):
            char = key.char
            if char is not None:
                return char.lower(), getattr(key, "vk", None)
            return f"<{key.vk}>", getattr(key, "vk", None)
        # Special key (keyboard.Key enum member)
        name = key.name if hasattr(key, "name") else str(key)
        vk = key.value.vk if hasattr(key, "value") and hasattr(key.value, "vk") else None
        return name.lower(), vk

    # -- callbacks ------------------------------------------------------------

    def _on_press(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        name, code = self._normalize_key(key)
        self._queue.put(KeyEvent(
            key=name,
            key_code=code,
            event_type=EventType.PRESS,
            timestamp_ms=KeyEvent.now_ms(),
            session_id=self.session_id,
        ))

    def _on_release(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        name, code = self._normalize_key(key)
        self._queue.put(KeyEvent(
            key=name,
            key_code=code,
            event_type=EventType.RELEASE,
            timestamp_ms=KeyEvent.now_ms(),
            session_id=self.session_id,
        ))

    # -- mouse callbacks ------------------------------------------------------

    def _on_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        btn_name = _BUTTON_NAMES.get(button, str(button))
        self._mouse_queue.put(MouseEvent(
            event_type=MouseEventType.CLICK,
            x=x, y=y,
            button=btn_name,
            pressed=pressed,
            timestamp_ms=MouseEvent.now_ms(),
            session_id=self.session_id,
        ))

    def _on_scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        self._mouse_queue.put(MouseEvent(
            event_type=MouseEventType.SCROLL,
            x=x, y=y,
            scroll_dx=dx, scroll_dy=dy,
            timestamp_ms=MouseEvent.now_ms(),
            session_id=self.session_id,
        ))

    def _on_move(self, x: int, y: int) -> None:
        """Sample mouse position at most once per second to avoid flooding."""
        now = time.time() * 1000
        if now - self._last_mouse_sample_ms < 1000:
            return
        self._last_mouse_sample_ms = now
        self._last_mouse_pos = (x, y)
        self._mouse_queue.put(MouseEvent(
            event_type=MouseEventType.MOVE_SAMPLE,
            x=x, y=y,
            timestamp_ms=now,
            session_id=self.session_id,
        ))

    # -- flush loop (runs in its own thread) ----------------------------------

    def _drain_queue(self) -> list[KeyEvent]:
        batch: list[KeyEvent] = []
        try:
            while True:
                batch.append(self._queue.get_nowait())
        except queue.Empty:
            pass
        return batch

    def _drain_mouse_queue(self) -> list[MouseEvent]:
        batch: list[MouseEvent] = []
        try:
            while True:
                batch.append(self._mouse_queue.get_nowait())
        except queue.Empty:
            pass
        return batch

    def _poll_active_window(self) -> None:
        """Check the foreground window and record changes."""
        info = get_active_window()
        if info is None:
            return

        now_ms = time.time() * 1000

        # Same window -- nothing to do
        prev = self._current_window
        if prev and prev.process_name == info.process_name and prev.title == info.title:
            return

        # Window changed -- close previous, open new
        if self._current_window_id is not None:
            self.db.end_window_activity(self._current_window_id, now_ms)

        self._current_window = info
        self._current_window_id = self.db.insert_window_activity(
            session_id=self.session_id,
            window_title=info.title,
            process_name=info.process_name,
            started_ms=now_ms,
        )

    def _flush_loop(self) -> None:
        while self._running:
            time.sleep(self.flush_interval)
            self._poll_active_window()
            batch = self._drain_queue()
            if batch:
                self.db.insert_events_batch(batch)
                self._count += len(batch)
            mouse_batch = self._drain_mouse_queue()
            if mouse_batch:
                self.db.insert_mouse_events_batch(mouse_batch)
        # Final drain on shutdown
        if self._current_window_id is not None:
            self.db.end_window_activity(self._current_window_id, time.time() * 1000)
        batch = self._drain_queue()
        if batch:
            self.db.insert_events_batch(batch)
            self._count += len(batch)
        mouse_batch = self._drain_mouse_queue()
        if mouse_batch:
            self.db.insert_mouse_events_batch(mouse_batch)

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        self._running = True
        self._listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )
        self._listener.start()
        self._mouse_listener = mouse.Listener(
            on_click=self._on_click,
            on_scroll=self._on_scroll,
            on_move=self._on_move,
        )
        self._mouse_listener.start()
        self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True)
        self._flush_thread.start()

    def stop(self) -> None:
        self._running = False
        if self._listener:
            self._listener.stop()
            self._listener.join(timeout=3.0)
        if self._mouse_listener:
            self._mouse_listener.stop()
            self._mouse_listener.join(timeout=3.0)
        if self._flush_thread:
            self._flush_thread.join(timeout=5.0)

    @property
    def keystroke_count(self) -> int:
        return self._count


def run_capture(db_path: Path, context: str | None = None) -> None:
    """Entry point for the capture process."""
    db = Database(path=db_path)
    session_id = db.start_session(context=context or "capture")

    listener = KeystrokeListener(db, session_id)

    def _shutdown(sig: int, frame: object) -> None:
        listener.stop()
        db.end_session(session_id)
        db.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    listener.start()

    # Block until killed
    try:
        while True:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        listener.stop()
        db.end_session(session_id)
        db.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Keystroke capture daemon")
    parser.add_argument("--db-path", type=Path, required=True)
    parser.add_argument("--context", type=str, default="capture")
    args = parser.parse_args()
    run_capture(args.db_path, args.context)
