"""Focus monitor -- polls the DB and computes live focus scores."""
from __future__ import annotations

import signal
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from keylog.focus.alerts import Alert, AlertDispatcher
from keylog.focus.config import FocusConfig
from keylog.focus.scorer import FocusScorer, FocusSnapshot
from keylog.storage.database import Database


@dataclass
class FocusSessionSummary:
    start_time: str
    end_time: str
    duration_minutes: float
    avg_score: float
    min_score: int
    max_score: int
    total_switches: int
    total_alerts: int
    alert_breakdown: dict[str, int]
    distracting_app_seconds: float
    productive_app_seconds: float
    score_over_time: list[tuple[float, int]]  # (elapsed_min, score)


class FocusMonitor:
    """Orchestrates focus tracking: polling, scoring, alerting."""

    def __init__(self, db: Database, config: FocusConfig) -> None:
        self.db = db
        self.config = config
        self.scorer = FocusScorer(db, config)
        self.alerter = AlertDispatcher(config)
        self.snapshots: deque[FocusSnapshot] = deque(maxlen=3600)  # ~5hrs at 5s intervals
        self.running = False
        self._start_time: float = 0
        self._session_db_id: int | None = None

    def start_session(self) -> None:
        """Record focus session start in DB."""
        self._start_time = time.time()
        self.running = True

        # Create DB record
        self._session_db_id = self._insert_focus_session()

    def tick(self) -> tuple[FocusSnapshot, Alert | None]:
        """Run one scoring cycle. Returns snapshot and optional alert."""
        # Refresh DB snapshot for fresh data
        self.db.refresh_snapshot()

        snapshot = self.scorer.compute()
        prev = self.snapshots[-1] if self.snapshots else None
        alert = self.alerter.check(snapshot, prev)
        self.snapshots.append(snapshot)

        # Persist snapshot
        if self._session_db_id is not None:
            self._insert_snapshot(snapshot)
            if alert:
                self._insert_alert(alert)

        return snapshot, alert

    @property
    def elapsed_minutes(self) -> float:
        if self._start_time == 0:
            return 0.0
        return (time.time() - self._start_time) / 60.0

    @property
    def remaining_minutes(self) -> float:
        return max(0, self.config.duration_minutes - self.elapsed_minutes)

    @property
    def is_expired(self) -> bool:
        return self.elapsed_minutes >= self.config.duration_minutes

    def end_session(self) -> FocusSessionSummary:
        """Finalize session and return summary."""
        self.running = False
        end_time = datetime.now(timezone.utc).isoformat()

        scores = [s.score for s in self.snapshots]
        avg_score = sum(scores) / len(scores) if scores else 0
        min_score = min(scores) if scores else 0
        max_score = max(scores) if scores else 0

        # Count total switches from snapshots
        total_switches = 0
        for s in self.snapshots:
            total_switches = max(total_switches, int(s.switch_rate * self.elapsed_minutes))

        # Alert breakdown
        alert_breakdown: dict[str, int] = {}
        for a in self.alerter.alerts:
            alert_breakdown[a.alert_type] = alert_breakdown.get(a.alert_type, 0) + 1

        # Time in distracting vs productive
        distracting_sec = sum(
            self.config.poll_interval_sec
            for s in self.snapshots
            if s.is_distracting
        )
        productive_sec = sum(
            self.config.poll_interval_sec
            for s in self.snapshots
            if s.productive_ratio > 0.5 and not s.is_distracting
        )

        # Score timeline
        score_timeline = [
            ((s.timestamp - self._start_time) / 60.0, s.score)
            for s in self.snapshots
        ]

        summary = FocusSessionSummary(
            start_time=datetime.fromtimestamp(self._start_time, tz=timezone.utc).isoformat(),
            end_time=end_time,
            duration_minutes=self.elapsed_minutes,
            avg_score=avg_score,
            min_score=min_score,
            max_score=max_score,
            total_switches=total_switches,
            total_alerts=len(self.alerter.alerts),
            alert_breakdown=alert_breakdown,
            distracting_app_seconds=distracting_sec,
            productive_app_seconds=productive_sec,
            score_over_time=score_timeline,
        )

        # Update DB record
        if self._session_db_id is not None:
            self._update_focus_session(summary)

        return summary

    # -- DB persistence --------------------------------------------------------

    def _insert_focus_session(self) -> int:
        import json
        with self.db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO focus_sessions (start_time, duration_minutes, config_json) "
                "VALUES (?, ?, ?)",
                (
                    datetime.fromtimestamp(self._start_time, tz=timezone.utc).isoformat(),
                    self.config.duration_minutes,
                    json.dumps({
                        "threshold": self.config.score_threshold,
                        "distracting_apps": self.config.distracting_apps,
                    }),
                ),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def _update_focus_session(self, summary: FocusSessionSummary) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE focus_sessions SET end_time=?, avg_score=?, min_score=?, max_score=?, "
                "total_switches=?, total_alerts=?, distracting_app_seconds=?, "
                "productive_app_seconds=? WHERE id=?",
                (
                    summary.end_time,
                    summary.avg_score,
                    summary.min_score,
                    summary.max_score,
                    summary.total_switches,
                    summary.total_alerts,
                    summary.distracting_app_seconds,
                    summary.productive_app_seconds,
                    self._session_db_id,
                ),
            )

    def _insert_snapshot(self, snap: FocusSnapshot) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO focus_snapshots "
                "(focus_session_id, timestamp_ms, score, switch_rate, productive_ratio, "
                "typing_cv, focus_block_minutes, current_app) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self._session_db_id,
                    snap.timestamp * 1000,
                    snap.score,
                    snap.switch_rate,
                    snap.productive_ratio,
                    snap.typing_cv,
                    snap.focus_block_minutes,
                    snap.current_app,
                ),
            )

    def _insert_alert(self, alert: Alert) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO focus_alerts (focus_session_id, timestamp_ms, alert_type, message) "
                "VALUES (?, ?, ?, ?)",
                (
                    self._session_db_id,
                    alert.timestamp * 1000,
                    alert.alert_type,
                    alert.message,
                ),
            )
