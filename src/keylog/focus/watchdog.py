"""Background focus watchdog -- runs headless alongside the capture daemon.

Unlike `keylog focus start` (which shows a live terminal UI), the watchdog
runs silently in the background and only surfaces when you're being
scatterbrained, via Windows toast notifications.

It does NOT need a terminal open. Launch it and forget about it.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

# Ensure imports resolve when launched standalone
_src_dir = str(Path(__file__).resolve().parent.parent.parent)
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from keylog.focus.alerts import AlertDispatcher, _send_notification
from keylog.focus.config import FocusConfig
from keylog.focus.scorer import FocusScorer
from keylog.storage.database import Database

DATA_DIR = Path.home() / "keylogger" / "data"
WATCHDOG_PID_FILE = DATA_DIR / "watchdog.pid"
WATCHDOG_INFO_FILE = DATA_DIR / "watchdog.json"


def _write_pid() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    WATCHDOG_PID_FILE.write_text(str(os.getpid()))
    WATCHDOG_INFO_FILE.write_text(json.dumps({
        "pid": os.getpid(),
        "started_at": time.time(),
    }))


def _cleanup() -> None:
    WATCHDOG_PID_FILE.unlink(missing_ok=True)
    WATCHDOG_INFO_FILE.unlink(missing_ok=True)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def is_watchdog_running() -> bool:
    if not WATCHDOG_PID_FILE.exists():
        return False
    pid = int(WATCHDOG_PID_FILE.read_text().strip())
    if _pid_alive(pid):
        return True
    # Stale PID
    _cleanup()
    return False


def stop_watchdog() -> bool:
    if not WATCHDOG_PID_FILE.exists():
        return False
    pid = int(WATCHDOG_PID_FILE.read_text().strip())
    try:
        os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, OSError):
        pass
    _cleanup()
    return True


def run_watchdog(db_path: Path, poll_sec: float = 10.0) -> None:
    """Main watchdog loop. Runs forever until killed."""
    _write_pid()

    config = FocusConfig.load()
    config.poll_interval_sec = poll_sec
    db = Database(path=db_path)
    scorer = FocusScorer(db, config)
    alerter = AlertDispatcher(config)

    # Send a startup notification so you know it's working
    _send_notification("Focus watchdog is running. I'll alert you if you get scattered.", "score_drop")

    def _shutdown(sig: int, frame: object) -> None:
        _cleanup()
        db.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    prev_snapshot = None

    try:
        while True:
            time.sleep(poll_sec)

            # Refresh DB snapshot to get latest capture data
            db.refresh_snapshot()

            snapshot = scorer.compute()
            alert = alerter.check(snapshot, prev_snapshot)
            prev_snapshot = snapshot

            # Log to file for debugging (last snapshot only)
            _write_status(snapshot)

    except (KeyboardInterrupt, SystemExit):
        _cleanup()
        db.close()


def _write_status(snapshot) -> None:
    """Write latest snapshot to a status file for `keylog focus status`."""
    status = {
        "timestamp": snapshot.timestamp,
        "score": snapshot.score,
        "switch_rate": round(snapshot.switch_rate, 2),
        "productive_ratio": round(snapshot.productive_ratio, 2),
        "typing_cv": round(snapshot.typing_cv, 2),
        "focus_block_minutes": round(snapshot.focus_block_minutes, 1),
        "current_app": snapshot.current_app,
        "is_distracting": snapshot.is_distracting,
        "keystrokes_last_min": snapshot.keystrokes_last_min,
    }
    status_file = DATA_DIR / "watchdog_status.json"
    status_file.write_text(json.dumps(status))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Focus watchdog daemon")
    parser.add_argument("--db-path", type=Path, default=DATA_DIR / "keylog.db")
    parser.add_argument("--poll", type=float, default=10.0, help="Poll interval in seconds")
    args = parser.parse_args()
    run_watchdog(args.db_path, args.poll)
