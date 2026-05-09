"""Focus session history and trend analysis."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from keylog.storage.database import Database


@dataclass(slots=True)
class FocusSessionRecord:
    id: int
    start_time: str
    end_time: str | None
    duration_minutes: int
    avg_score: float | None
    min_score: float | None
    max_score: float | None
    total_switches: int
    total_alerts: int
    distracting_app_seconds: float
    productive_app_seconds: float


@dataclass(slots=True)
class FocusTrends:
    total_sessions: int
    total_focus_minutes: float
    avg_score: float
    best_score: float
    worst_score: float
    avg_alerts_per_session: float
    avg_distracting_pct: float
    scores_over_time: list[tuple[str, float]]  # (date, avg_score)
    improving: bool  # True if recent scores > older scores


def get_focus_history(db: Database, limit: int = 50) -> list[FocusSessionRecord]:
    conn = db._get_conn()
    rows = conn.execute(
        "SELECT * FROM focus_sessions ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [
        FocusSessionRecord(
            id=r["id"],
            start_time=r["start_time"],
            end_time=r["end_time"],
            duration_minutes=r["duration_minutes"],
            avg_score=r["avg_score"],
            min_score=r["min_score"],
            max_score=r["max_score"],
            total_switches=r["total_switches"] or 0,
            total_alerts=r["total_alerts"] or 0,
            distracting_app_seconds=r["distracting_app_seconds"] or 0,
            productive_app_seconds=r["productive_app_seconds"] or 0,
        )
        for r in rows
    ]


def compute_focus_trends(db: Database, days: int = 30) -> FocusTrends | None:
    sessions = get_focus_history(db, limit=500)
    completed = [s for s in sessions if s.avg_score is not None]

    if not completed:
        return None

    total_minutes = sum(s.duration_minutes for s in completed)
    avg_scores = [s.avg_score for s in completed if s.avg_score is not None]
    avg_score = sum(avg_scores) / len(avg_scores)
    best = max(avg_scores)
    worst = min(avg_scores)

    total_alerts = sum(s.total_alerts for s in completed)
    avg_alerts = total_alerts / len(completed)

    # Distraction percentage
    total_distracting = sum(s.distracting_app_seconds for s in completed)
    total_productive = sum(s.productive_app_seconds for s in completed)
    total_tracked = total_distracting + total_productive
    avg_distracting_pct = (total_distracting / total_tracked * 100) if total_tracked > 0 else 0

    # Scores grouped by date
    date_scores: dict[str, list[float]] = {}
    for s in completed:
        date = s.start_time[:10]
        if s.avg_score is not None:
            date_scores.setdefault(date, []).append(s.avg_score)

    scores_over_time = [
        (date, sum(scores) / len(scores))
        for date, scores in sorted(date_scores.items())
    ]

    # Trend: compare first half vs second half
    improving = False
    if len(avg_scores) >= 4:
        mid = len(avg_scores) // 2
        # Sessions are in reverse chronological order
        recent_avg = sum(avg_scores[:mid]) / mid
        older_avg = sum(avg_scores[mid:]) / (len(avg_scores) - mid)
        improving = recent_avg > older_avg

    return FocusTrends(
        total_sessions=len(completed),
        total_focus_minutes=total_minutes,
        avg_score=avg_score,
        best_score=best,
        worst_score=worst,
        avg_alerts_per_session=avg_alerts,
        avg_distracting_pct=avg_distracting_pct,
        scores_over_time=scores_over_time,
        improving=improving,
    )
