from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator

from keylog.capture.events import EventType, KeyEvent, MouseEvent

_WIN_DB = Path("/mnt/c/Users/carlu/keylogger/data/keylog.db")


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except (FileNotFoundError, PermissionError):
        return False


def _default_db_path() -> Path:
    """Resolve the DB path.

    On WSL2, SQLite WAL mode doesn't work across the 9p filesystem boundary,
    so we snapshot the Windows DB to a local tmpdir for read-only analysis.
    For writes (capture), we use the native Windows path directly.
    """
    if _is_wsl() and _WIN_DB.exists():
        import shutil
        import tempfile
        local = Path(tempfile.gettempdir()) / "keylog_snapshot.db"
        # Copy the main DB file (skip WAL -- SQLite will recover)
        shutil.copy2(str(_WIN_DB), str(local))
        # Also copy WAL/SHM if present so the snapshot is up-to-date
        for ext in ("-wal", "-shm"):
            src = _WIN_DB.parent / (_WIN_DB.name + ext)
            dst = local.parent / (local.name + ext)
            if src.exists():
                shutil.copy2(str(src), str(dst))
            elif dst.exists():
                dst.unlink()
        return local
    return Path.home() / "keylogger" / "data" / "keylog.db"


DEFAULT_DB_PATH = _default_db_path()

SCHEMA = """\
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_time TEXT NOT NULL,
    end_time TEXT,
    total_keystrokes INTEGER DEFAULT 0,
    context TEXT
);

CREATE TABLE IF NOT EXISTS keystrokes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    key_code INTEGER,
    event_type TEXT NOT NULL,
    timestamp_ms REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);

CREATE INDEX IF NOT EXISTS idx_ks_session ON keystrokes(session_id);
CREATE INDEX IF NOT EXISTS idx_ks_ts ON keystrokes(timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_ks_key ON keystrokes(key);

CREATE TABLE IF NOT EXISTS key_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period TEXT NOT NULL,
    period_start TEXT NOT NULL,
    key TEXT NOT NULL,
    count INTEGER NOT NULL,
    avg_latency_ms REAL,
    median_latency_ms REAL,
    p95_latency_ms REAL,
    std_dev_ms REAL,
    error_rate REAL,
    UNIQUE(period, period_start, key)
);

CREATE TABLE IF NOT EXISTS bigram_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period TEXT NOT NULL,
    period_start TEXT NOT NULL,
    key_from TEXT NOT NULL,
    key_to TEXT NOT NULL,
    count INTEGER NOT NULL,
    avg_latency_ms REAL,
    median_latency_ms REAL,
    p95_latency_ms REAL,
    std_dev_ms REAL,
    UNIQUE(period, period_start, key_from, key_to)
);

CREATE TABLE IF NOT EXISTS window_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    window_title TEXT,
    process_name TEXT,
    started_ms REAL NOT NULL,
    ended_ms REAL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_wa_session ON window_activity(session_id);
CREATE INDEX IF NOT EXISTS idx_wa_time ON window_activity(started_ms);

CREATE TABLE IF NOT EXISTS window_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL UNIQUE,
    match_field TEXT NOT NULL DEFAULT 'process_name',
    is_typing INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS mouse_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    button TEXT,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    pressed INTEGER,
    scroll_dx INTEGER DEFAULT 0,
    scroll_dy INTEGER DEFAULT 0,
    timestamp_ms REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_me_session ON mouse_events(session_id);
CREATE INDEX IF NOT EXISTS idx_me_ts ON mouse_events(timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_me_type ON mouse_events(event_type);

CREATE TABLE IF NOT EXISTS focus_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_time TEXT NOT NULL,
    end_time TEXT,
    duration_minutes INTEGER NOT NULL,
    avg_score REAL,
    min_score REAL,
    max_score REAL,
    total_switches INTEGER DEFAULT 0,
    total_alerts INTEGER DEFAULT 0,
    distracting_app_seconds REAL DEFAULT 0,
    productive_app_seconds REAL DEFAULT 0,
    config_json TEXT
);

CREATE TABLE IF NOT EXISTS focus_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    focus_session_id INTEGER NOT NULL,
    timestamp_ms REAL NOT NULL,
    score INTEGER NOT NULL,
    switch_rate REAL,
    productive_ratio REAL,
    typing_cv REAL,
    focus_block_minutes REAL,
    current_app TEXT,
    FOREIGN KEY (focus_session_id) REFERENCES focus_sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_fs_session ON focus_snapshots(focus_session_id);
CREATE INDEX IF NOT EXISTS idx_fs_ts ON focus_snapshots(timestamp_ms);

CREATE TABLE IF NOT EXISTS focus_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    focus_session_id INTEGER NOT NULL,
    timestamp_ms REAL NOT NULL,
    alert_type TEXT NOT NULL,
    message TEXT,
    FOREIGN KEY (focus_session_id) REFERENCES focus_sessions(id)
);
"""


def _copy_win_db(target: Path) -> None:
    """Copy the Windows-side DB (and WAL/SHM) to a local path."""
    import shutil
    shutil.copy2(str(_WIN_DB), str(target))
    for ext in ("-wal", "-shm"):
        src = _WIN_DB.parent / (_WIN_DB.name + ext)
        dst = target.parent / (target.name + ext)
        if src.exists():
            shutil.copy2(str(src), str(dst))
        elif dst.exists():
            dst.unlink()


class Database:
    def __init__(self, path: Path = DEFAULT_DB_PATH) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        self._init_schema()

    # -- connection management ------------------------------------------------

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(
                str(self.path), timeout=10, check_same_thread=False,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        return self._conn

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _init_schema(self) -> None:
        with self.transaction() as conn:
            conn.executescript(SCHEMA)

    def refresh_snapshot(self) -> None:
        """Re-copy the Windows DB for fresh data. Only meaningful on WSL2."""
        if not (_is_wsl() and _WIN_DB.exists()):
            return
        # Close existing connection so we can overwrite the file
        self.close()
        _copy_win_db(self.path)

    # -- sessions -------------------------------------------------------------

    def start_session(self, context: str | None = None) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO sessions (start_time, context) VALUES (?, ?)",
                (datetime.now(timezone.utc).isoformat(), context),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def end_session(self, session_id: int) -> None:
        with self.transaction() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM keystrokes WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0]
            conn.execute(
                "UPDATE sessions SET end_time = ?, total_keystrokes = ? WHERE id = ?",
                (datetime.now(timezone.utc).isoformat(), count, session_id),
            )

    def get_sessions(self, limit: int = 50) -> list[dict]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM sessions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    # -- keystrokes -----------------------------------------------------------

    def insert_events_batch(self, events: list[KeyEvent]) -> None:
        if not events:
            return
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO keystrokes (session_id, key, key_code, event_type, timestamp_ms) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (e.session_id, e.key, e.key_code, e.event_type.value, e.timestamp_ms)
                    for e in events
                ],
            )

    def get_press_events(
        self,
        session_id: int | None = None,
        since_ms: float | None = None,
    ) -> list[dict]:
        query = "SELECT * FROM keystrokes WHERE event_type = 'press'"
        params: list = []
        if session_id is not None:
            query += " AND session_id = ?"
            params.append(session_id)
        if since_ms is not None:
            query += " AND timestamp_ms >= ?"
            params.append(since_ms)
        query += " ORDER BY timestamp_ms ASC"
        conn = self._get_conn()
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_total_keystrokes(self, since_ms: float | None = None) -> int:
        query = "SELECT COUNT(*) FROM keystrokes WHERE event_type = 'press'"
        params: list = []
        if since_ms is not None:
            query += " AND timestamp_ms >= ?"
            params.append(since_ms)
        conn = self._get_conn()
        return conn.execute(query, params).fetchone()[0]

    # -- materialized stats ---------------------------------------------------

    def upsert_key_stats(self, period: str, period_start: str, stats: list[dict]) -> None:
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO key_stats (period, period_start, key, count, "
                "avg_latency_ms, median_latency_ms, p95_latency_ms, std_dev_ms, error_rate) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(period, period_start, key) DO UPDATE SET "
                "count=excluded.count, avg_latency_ms=excluded.avg_latency_ms, "
                "median_latency_ms=excluded.median_latency_ms, p95_latency_ms=excluded.p95_latency_ms, "
                "std_dev_ms=excluded.std_dev_ms, error_rate=excluded.error_rate",
                [
                    (period, period_start, s["key"], s["count"],
                     s["avg_latency_ms"], s["median_latency_ms"],
                     s["p95_latency_ms"], s["std_dev_ms"], s["error_rate"])
                    for s in stats
                ],
            )

    def upsert_bigram_stats(self, period: str, period_start: str, stats: list[dict]) -> None:
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO bigram_stats (period, period_start, key_from, key_to, count, "
                "avg_latency_ms, median_latency_ms, p95_latency_ms, std_dev_ms) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(period, period_start, key_from, key_to) DO UPDATE SET "
                "count=excluded.count, avg_latency_ms=excluded.avg_latency_ms, "
                "median_latency_ms=excluded.median_latency_ms, p95_latency_ms=excluded.p95_latency_ms, "
                "std_dev_ms=excluded.std_dev_ms",
                [
                    (period, period_start, s["key_from"], s["key_to"], s["count"],
                     s["avg_latency_ms"], s["median_latency_ms"],
                     s["p95_latency_ms"], s["std_dev_ms"])
                    for s in stats
                ],
            )

    def get_key_stats_history(self, key: str, period: str = "daily", limit: int = 30) -> list[dict]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM key_stats WHERE key = ? AND period = ? "
            "ORDER BY period_start DESC LIMIT ?",
            (key, period, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- window activity --------------------------------------------------------

    def insert_window_activity(
        self,
        session_id: int,
        window_title: str,
        process_name: str,
        started_ms: float,
    ) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO window_activity (session_id, window_title, process_name, started_ms) "
                "VALUES (?, ?, ?, ?)",
                (session_id, window_title, process_name, started_ms),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def end_window_activity(self, activity_id: int, ended_ms: float) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE window_activity SET ended_ms = ? WHERE id = ?",
                (ended_ms, activity_id),
            )

    def get_window_activity(
        self,
        session_id: int | None = None,
        since_ms: float | None = None,
    ) -> list[dict]:
        query = "SELECT * FROM window_activity WHERE 1=1"
        params: list = []
        if session_id is not None:
            query += " AND session_id = ?"
            params.append(session_id)
        if since_ms is not None:
            query += " AND started_ms >= ?"
            params.append(since_ms)
        query += " ORDER BY started_ms ASC"
        conn = self._get_conn()
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_typing_time_ranges(
        self,
        session_id: int | None = None,
        since_ms: float | None = None,
    ) -> list[tuple[float, float]]:
        """Return (start_ms, end_ms) ranges where the active window is a typing context."""
        rules = self.get_window_rules()
        non_typing = [r for r in rules if not r["is_typing"]]

        activities = self.get_window_activity(session_id=session_id, since_ms=since_ms)
        ranges: list[tuple[float, float]] = []

        for act in activities:
            if act["ended_ms"] is None:
                continue
            excluded = False
            for rule in non_typing:
                field_val = (act.get(rule["match_field"]) or "").lower()
                if rule["pattern"].lower() in field_val:
                    excluded = True
                    break
            if not excluded:
                ranges.append((act["started_ms"], act["ended_ms"]))

        return ranges

    def get_press_events_typing_only(
        self,
        session_id: int | None = None,
        since_ms: float | None = None,
    ) -> list[dict]:
        """Get press events filtered to only typing time ranges."""
        ranges = self.get_typing_time_ranges(session_id=session_id, since_ms=since_ms)
        if not ranges:
            # No window data -- fall back to all events
            return self.get_press_events(session_id=session_id, since_ms=since_ms)

        all_events = self.get_press_events(session_id=session_id, since_ms=since_ms)
        return [
            e for e in all_events
            if any(start <= e["timestamp_ms"] <= end for start, end in ranges)
        ]

    # -- window rules -----------------------------------------------------------

    def get_window_rules(self) -> list[dict]:
        conn = self._get_conn()
        rows = conn.execute("SELECT * FROM window_rules ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def add_window_rule(self, pattern: str, is_typing: bool, match_field: str = "process_name") -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO window_rules (pattern, match_field, is_typing) VALUES (?, ?, ?) "
                "ON CONFLICT(pattern) DO UPDATE SET is_typing=excluded.is_typing, match_field=excluded.match_field",
                (pattern, match_field, int(is_typing)),
            )

    def remove_window_rule(self, pattern: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute("DELETE FROM window_rules WHERE pattern = ?", (pattern,))
            return cur.rowcount > 0

    def get_window_summary(self, since_ms: float | None = None) -> list[dict]:
        """Get aggregated window usage stats for review."""
        query = """
            SELECT process_name,
                   COUNT(*) as segments,
                   SUM(CASE WHEN ended_ms IS NOT NULL THEN ended_ms - started_ms ELSE 0 END) as total_ms
            FROM window_activity
        """
        params: list = []
        if since_ms is not None:
            query += " WHERE started_ms >= ?"
            params.append(since_ms)
        query += " GROUP BY process_name ORDER BY total_ms DESC"
        conn = self._get_conn()
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # -- mouse events -----------------------------------------------------------

    def insert_mouse_events_batch(self, events: list[MouseEvent]) -> None:
        if not events:
            return
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO mouse_events (session_id, event_type, button, x, y, "
                "pressed, scroll_dx, scroll_dy, timestamp_ms) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (e.session_id, e.event_type.value, e.button, e.x, e.y,
                     int(e.pressed) if e.pressed is not None else None,
                     e.scroll_dx, e.scroll_dy, e.timestamp_ms)
                    for e in events
                ],
            )

    def get_mouse_events(
        self,
        session_id: int | None = None,
        since_ms: float | None = None,
        event_type: str | None = None,
    ) -> list[dict]:
        query = "SELECT * FROM mouse_events WHERE 1=1"
        params: list = []
        if session_id is not None:
            query += " AND session_id = ?"
            params.append(session_id)
        if since_ms is not None:
            query += " AND timestamp_ms >= ?"
            params.append(since_ms)
        if event_type is not None:
            query += " AND event_type = ?"
            params.append(event_type)
        query += " ORDER BY timestamp_ms ASC"
        conn = self._get_conn()
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_mouse_click_count(self, since_ms: float | None = None) -> int:
        query = "SELECT COUNT(*) FROM mouse_events WHERE event_type = 'click' AND pressed = 1"
        params: list = []
        if since_ms is not None:
            query += " AND timestamp_ms >= ?"
            params.append(since_ms)
        conn = self._get_conn()
        return conn.execute(query, params).fetchone()[0]

    def get_mouse_scroll_total(self, since_ms: float | None = None) -> int:
        query = "SELECT COALESCE(SUM(ABS(scroll_dy)), 0) FROM mouse_events WHERE event_type = 'scroll'"
        params: list = []
        if since_ms is not None:
            query += " AND timestamp_ms >= ?"
            params.append(since_ms)
        conn = self._get_conn()
        return conn.execute(query, params).fetchone()[0]

    def get_mouse_distance(self, since_ms: float | None = None) -> float:
        """Compute total mouse distance in pixels from move_sample events."""
        events = self.get_mouse_events(since_ms=since_ms, event_type="move_sample")
        if len(events) < 2:
            return 0.0
        total = 0.0
        for i in range(1, len(events)):
            dx = events[i]["x"] - events[i - 1]["x"]
            dy = events[i]["y"] - events[i - 1]["y"]
            total += (dx * dx + dy * dy) ** 0.5
        return total
