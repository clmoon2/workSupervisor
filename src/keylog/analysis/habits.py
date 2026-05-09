"""Habit analysis -- long-term usage patterns across days and weeks.

Combines keyboard, mouse, and window data to build a picture of
how you use your computer over time.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from keylog.storage.database import Database

# Idle threshold: no keyboard or mouse activity for this long = idle
IDLE_THRESHOLD_MS = 120_000  # 2 minutes


@dataclass(slots=True)
class HourlyBucket:
    hour: int  # 0-23
    keystrokes: int = 0
    clicks: int = 0
    scrolls: int = 0
    active_ms: float = 0.0


@dataclass(slots=True)
class AppUsage:
    process_name: str
    total_ms: float = 0.0
    segments: int = 0
    keystrokes: int = 0
    clicks: int = 0

    @property
    def total_minutes(self) -> float:
        return self.total_ms / 60_000


@dataclass(slots=True)
class DaySummary:
    date: str  # YYYY-MM-DD
    total_active_ms: float = 0.0
    total_idle_ms: float = 0.0
    keystrokes: int = 0
    mouse_clicks: int = 0
    mouse_scrolls: int = 0
    mouse_distance_px: float = 0.0
    window_switches: int = 0
    top_apps: list[AppUsage] = field(default_factory=list)
    hourly: list[HourlyBucket] = field(default_factory=list)

    @property
    def total_active_hours(self) -> float:
        return self.total_active_ms / 3_600_000

    @property
    def total_idle_hours(self) -> float:
        return self.total_idle_ms / 3_600_000


@dataclass(slots=True)
class HabitReport:
    days: list[DaySummary]
    total_keystrokes: int = 0
    total_clicks: int = 0
    total_scrolls: int = 0
    total_distance_px: float = 0.0
    total_active_ms: float = 0.0
    total_idle_ms: float = 0.0
    avg_daily_active_hours: float = 0.0
    peak_hour: int = 0  # most active hour of day
    most_used_app: str = ""
    window_switches_per_hour: float = 0.0


def _ms_to_date(ms: float) -> str:
    """Convert epoch ms to YYYY-MM-DD string."""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def _ms_to_hour(ms: float) -> int:
    """Convert epoch ms to hour of day (0-23) in local time."""
    return datetime.fromtimestamp(ms / 1000).hour


def _compute_active_idle(
    key_events: list[dict],
    mouse_events: list[dict],
) -> tuple[float, float]:
    """Compute active and idle time from combined event streams."""
    # Merge all event timestamps
    timestamps = sorted(
        [e["timestamp_ms"] for e in key_events] +
        [e["timestamp_ms"] for e in mouse_events]
    )
    if len(timestamps) < 2:
        return 0.0, 0.0

    active_ms = 0.0
    idle_ms = 0.0
    for i in range(1, len(timestamps)):
        gap = timestamps[i] - timestamps[i - 1]
        if gap <= IDLE_THRESHOLD_MS:
            active_ms += gap
        else:
            idle_ms += gap

    return active_ms, idle_ms


def compute_day_summary(
    db: Database,
    day_start_ms: float,
    day_end_ms: float,
    date_str: str,
) -> DaySummary:
    """Compute a full summary for a single day."""
    key_events = db.get_press_events(since_ms=day_start_ms)
    key_events = [e for e in key_events if e["timestamp_ms"] < day_end_ms]

    mouse_events = db.get_mouse_events(since_ms=day_start_ms)
    mouse_events = [e for e in mouse_events if e["timestamp_ms"] < day_end_ms]

    mouse_clicks = [e for e in mouse_events if e["event_type"] == "click" and e.get("pressed")]
    mouse_scrolls = [e for e in mouse_events if e["event_type"] == "scroll"]
    move_samples = [e for e in mouse_events if e["event_type"] == "move_sample"]

    # Mouse distance
    distance = 0.0
    for i in range(1, len(move_samples)):
        dx = move_samples[i]["x"] - move_samples[i - 1]["x"]
        dy = move_samples[i]["y"] - move_samples[i - 1]["y"]
        distance += math.sqrt(dx * dx + dy * dy)

    # Active/idle time
    active_ms, idle_ms = _compute_active_idle(key_events, mouse_events)

    # Window activity for this day
    window_acts = db.get_window_activity(since_ms=day_start_ms)
    window_acts = [a for a in window_acts if a["started_ms"] < day_end_ms]

    # Count window switches
    window_switches = max(0, len(window_acts) - 1)

    # Per-app usage
    app_map: dict[str, AppUsage] = {}
    for act in window_acts:
        name = act["process_name"] or "(unknown)"
        if name not in app_map:
            app_map[name] = AppUsage(process_name=name)
        app = app_map[name]
        app.segments += 1
        if act["ended_ms"] is not None:
            start = max(act["started_ms"], day_start_ms)
            end = min(act["ended_ms"], day_end_ms)
            app.total_ms += max(0, end - start)

    # Count keystrokes and clicks per app by timestamp overlap
    for ev in key_events:
        ts = ev["timestamp_ms"]
        for act in window_acts:
            if act["started_ms"] <= ts <= (act["ended_ms"] or float("inf")):
                name = act["process_name"] or "(unknown)"
                if name in app_map:
                    app_map[name].keystrokes += 1
                break

    for ev in mouse_clicks:
        ts = ev["timestamp_ms"]
        for act in window_acts:
            if act["started_ms"] <= ts <= (act["ended_ms"] or float("inf")):
                name = act["process_name"] or "(unknown)"
                if name in app_map:
                    app_map[name].clicks += 1
                break

    top_apps = sorted(app_map.values(), key=lambda a: a.total_ms, reverse=True)[:10]

    # Hourly breakdown
    hourly_map: dict[int, HourlyBucket] = defaultdict(lambda: HourlyBucket(hour=0))
    for ev in key_events:
        h = _ms_to_hour(ev["timestamp_ms"])
        if h not in hourly_map:
            hourly_map[h] = HourlyBucket(hour=h)
        hourly_map[h].keystrokes += 1

    for ev in mouse_clicks:
        h = _ms_to_hour(ev["timestamp_ms"])
        if h not in hourly_map:
            hourly_map[h] = HourlyBucket(hour=h)
        hourly_map[h].clicks += 1

    for ev in mouse_scrolls:
        h = _ms_to_hour(ev["timestamp_ms"])
        if h not in hourly_map:
            hourly_map[h] = HourlyBucket(hour=h)
        hourly_map[h].scrolls += abs(ev.get("scroll_dy", 0))

    hourly = sorted(hourly_map.values(), key=lambda b: b.hour)

    return DaySummary(
        date=date_str,
        total_active_ms=active_ms,
        total_idle_ms=idle_ms,
        keystrokes=len(key_events),
        mouse_clicks=len(mouse_clicks),
        mouse_scrolls=sum(abs(e.get("scroll_dy", 0)) for e in mouse_scrolls),
        mouse_distance_px=distance,
        window_switches=window_switches,
        top_apps=top_apps,
        hourly=hourly,
    )


def compute_habit_report(
    db: Database,
    days: int = 7,
    since_ms: float | None = None,
) -> HabitReport:
    """Build a multi-day habit report."""
    import time

    if since_ms is None:
        since_ms = (time.time() - days * 86400) * 1000

    now_ms = time.time() * 1000

    # Split into day buckets
    day_summaries: list[DaySummary] = []
    current_ms = since_ms

    while current_ms < now_ms:
        date_str = _ms_to_date(current_ms)
        # Find start of next day
        dt = datetime.fromtimestamp(current_ms / 1000, tz=timezone.utc)
        next_day = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        next_day_ms = (next_day.timestamp() + 86400) * 1000

        day_end = min(next_day_ms, now_ms)
        summary = compute_day_summary(db, current_ms, day_end, date_str)

        # Only include days that had activity
        if summary.keystrokes > 0 or summary.mouse_clicks > 0:
            day_summaries.append(summary)

        current_ms = next_day_ms

    if not day_summaries:
        return HabitReport(days=[])

    # Aggregate
    total_keys = sum(d.keystrokes for d in day_summaries)
    total_clicks = sum(d.mouse_clicks for d in day_summaries)
    total_scrolls = sum(d.mouse_scrolls for d in day_summaries)
    total_distance = sum(d.mouse_distance_px for d in day_summaries)
    total_active = sum(d.total_active_ms for d in day_summaries)
    total_idle = sum(d.total_idle_ms for d in day_summaries)
    total_switches = sum(d.window_switches for d in day_summaries)

    # Peak hour across all days
    hour_totals: dict[int, int] = defaultdict(int)
    for d in day_summaries:
        for h in d.hourly:
            hour_totals[h.hour] += h.keystrokes + h.clicks

    peak_hour = max(hour_totals, key=hour_totals.get, default=12)  # type: ignore[arg-type]

    # Most used app across all days
    app_totals: dict[str, float] = defaultdict(float)
    for d in day_summaries:
        for app in d.top_apps:
            app_totals[app.process_name] += app.total_ms

    most_used = max(app_totals, key=app_totals.get, default="")  # type: ignore[arg-type]

    active_days = len(day_summaries)
    avg_daily_active = (total_active / active_days / 3_600_000) if active_days > 0 else 0

    switches_per_hour = (total_switches / (total_active / 3_600_000)) if total_active > 0 else 0

    return HabitReport(
        days=day_summaries,
        total_keystrokes=total_keys,
        total_clicks=total_clicks,
        total_scrolls=total_scrolls,
        total_distance_px=total_distance,
        total_active_ms=total_active,
        total_idle_ms=total_idle,
        avg_daily_active_hours=avg_daily_active,
        peak_hour=peak_hour,
        most_used_app=most_used,
        window_switches_per_hour=switches_per_hour,
    )
