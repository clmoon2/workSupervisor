"""Daemon management -- start/stop/status for the capture process."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path.home() / "keylogger" / "data"
PID_FILE = DATA_DIR / "daemon.pid"
INFO_FILE = DATA_DIR / "daemon.json"
LISTENER_MODULE = Path(__file__).parent / "listener.py"


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except (FileNotFoundError, PermissionError):
        return False


def _wsl_to_win_path(p: Path) -> str:
    result = subprocess.run(
        ["wslpath", "-w", str(p)],
        capture_output=True, text=True,
    )
    return result.stdout.strip()


def _get_capture_cmd(db_path: Path) -> list[str]:
    """Build the command to launch the capture process.

    On WSL2 we use python.exe (Windows Python) so pynput can capture
    from the Windows input stack.  On native Linux/Windows we use the
    current interpreter.
    """
    if _is_wsl():
        win_script = _wsl_to_win_path(LISTENER_MODULE)
        win_db = _wsl_to_win_path(db_path)
        return ["python.exe", win_script, "--db-path", win_db]
    return [sys.executable, str(LISTENER_MODULE), "--db-path", str(db_path)]


@dataclass
class DaemonStatus:
    running: bool
    pid: int | None = None
    db_path: str | None = None
    started_at: float | None = None
    uptime_seconds: float | None = None


def _pid_alive(pid: int) -> bool:
    # On WSL2, the PID from Popen is a Linux-side interop shim PID.
    # Check it with os.kill first (works for both native and WSL).
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        pass
    # Fallback: check Windows task list if on WSL2
    if _is_wsl():
        try:
            result = subprocess.run(
                ["tasklist.exe", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True, timeout=5,
            )
            return str(pid) in result.stdout
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    return False


def start(db_path: Path) -> DaemonStatus:
    """Launch the capture daemon. Returns status."""
    status = get_status()
    if status.running:
        return status

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cmd = _get_capture_cmd(db_path)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    info = {
        "pid": proc.pid,
        "db_path": str(db_path),
        "started_at": time.time(),
    }
    PID_FILE.write_text(str(proc.pid))
    INFO_FILE.write_text(json.dumps(info))

    # Give it a moment to start (WSL2 interop needs more time)
    time.sleep(1.0 if _is_wsl() else 0.3)

    return get_status()


def stop() -> bool:
    """Stop the capture daemon. Returns True if it was running."""
    if not PID_FILE.exists():
        return False

    pid = int(PID_FILE.read_text().strip())

    try:
        if _is_wsl():
            subprocess.run(
                ["taskkill.exe", "/PID", str(pid), "/F"],
                capture_output=True,
            )
        else:
            os.kill(pid, signal.SIGTERM)
            # Wait for clean shutdown
            for _ in range(20):
                time.sleep(0.1)
                if not _pid_alive(pid):
                    break
            else:
                os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, OSError):
        pass

    PID_FILE.unlink(missing_ok=True)
    INFO_FILE.unlink(missing_ok=True)
    return True


def get_status() -> DaemonStatus:
    """Check current daemon status."""
    if not PID_FILE.exists():
        return DaemonStatus(running=False)

    pid = int(PID_FILE.read_text().strip())
    alive = _pid_alive(pid)

    if not alive:
        # Stale PID file
        PID_FILE.unlink(missing_ok=True)
        INFO_FILE.unlink(missing_ok=True)
        return DaemonStatus(running=False)

    info: dict = {}
    if INFO_FILE.exists():
        info = json.loads(INFO_FILE.read_text())

    started = info.get("started_at")
    uptime = (time.time() - started) if started else None

    return DaemonStatus(
        running=True,
        pid=pid,
        db_path=info.get("db_path"),
        started_at=started,
        uptime_seconds=uptime,
    )
