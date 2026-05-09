"""Rich terminal display for the habits report."""
from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from keylog.analysis.habits import HabitReport, compute_habit_report
from keylog.storage.database import Database

# Block characters for hourly activity chart
_BLOCKS = " ▁▂▃▄▅▆▇█"


def _bar_char(value: int, max_value: int) -> str:
    if max_value == 0:
        return _BLOCKS[0]
    idx = min(int(value / max_value * (len(_BLOCKS) - 1)), len(_BLOCKS) - 1)
    return _BLOCKS[idx]


def _format_duration(ms: float) -> str:
    hours = ms / 3_600_000
    if hours >= 1:
        return f"{hours:.1f}h"
    minutes = ms / 60_000
    if minutes >= 1:
        return f"{minutes:.0f}m"
    return f"{ms / 1000:.0f}s"


def _format_distance(px: float) -> str:
    if px >= 1_000_000:
        return f"{px / 1_000_000:.1f}M px"
    if px >= 1000:
        return f"{px / 1000:.1f}K px"
    return f"{px:.0f} px"


def print_habits_report(
    db: Database,
    console: Console | None = None,
    days: int = 7,
) -> None:
    """Print the habits analysis report."""
    con = console or Console()
    report = compute_habit_report(db, days=days)

    if not report.days:
        con.print("[yellow]No activity data found. Start capture with 'keylog capture'.[/]")
        return

    # -- Header panel ---------------------------------------------------------
    header = Text()
    header.append(f"  Days: {len(report.days)}", style="bold")
    header.append(f"    Active: {report.avg_daily_active_hours:.1f}h/day avg", style="bold cyan")
    header.append(f"    Peak Hour: {report.peak_hour:02d}:00", style="bold green")
    if report.most_used_app:
        header.append(f"    Top App: {report.most_used_app}", style="bold magenta")

    con.print(Panel(header, title=f"Usage Habits (last {days} days)", border_style="blue"))

    # -- Overview stats -------------------------------------------------------
    con.print()
    stats = Table(title="Activity Totals", border_style="cyan", show_header=False)
    stats.add_column("Metric", style="bold")
    stats.add_column("Value", justify="right")

    stats.add_row("Keystrokes", f"{report.total_keystrokes:,}")
    stats.add_row("Mouse Clicks", f"{report.total_clicks:,}")
    stats.add_row("Scroll (lines)", f"{report.total_scrolls:,}")
    stats.add_row("Mouse Distance", _format_distance(report.total_distance_px))
    stats.add_row("Active Time", _format_duration(report.total_active_ms))
    stats.add_row("Idle Time", _format_duration(report.total_idle_ms))
    stats.add_row("Window Switches/hr", f"{report.window_switches_per_hour:.1f}")

    con.print(stats)

    # -- Daily breakdown table ------------------------------------------------
    con.print()
    day_table = Table(title="Daily Breakdown", border_style="green")
    day_table.add_column("Date", style="bold")
    day_table.add_column("Active", justify="right")
    day_table.add_column("Keys", justify="right")
    day_table.add_column("Clicks", justify="right")
    day_table.add_column("Scrolls", justify="right")
    day_table.add_column("Distance", justify="right")
    day_table.add_column("Switches", justify="right")

    for d in report.days:
        day_table.add_row(
            d.date,
            _format_duration(d.total_active_ms),
            f"{d.keystrokes:,}",
            f"{d.mouse_clicks:,}",
            f"{d.mouse_scrolls:,}",
            _format_distance(d.mouse_distance_px),
            str(d.window_switches),
        )

    con.print(day_table)

    # -- Hourly activity heatmap ----------------------------------------------
    # Aggregate hourly across all days
    hour_totals: dict[int, int] = {}
    for d in report.days:
        for h in d.hourly:
            hour_totals[h.hour] = hour_totals.get(h.hour, 0) + h.keystrokes + h.clicks

    if hour_totals:
        con.print()
        max_val = max(hour_totals.values()) if hour_totals else 1
        chart_line = ""
        label_line = ""
        for h in range(24):
            val = hour_totals.get(h, 0)
            chart_line += _bar_char(val, max_val)
            label_line += str(h % 10) if h % 3 == 0 else " "

        hourly_text = Text()
        hourly_text.append("  ", style="dim")
        for h in range(24):
            val = hour_totals.get(h, 0)
            char = _bar_char(val, max_val)
            if h == report.peak_hour:
                hourly_text.append(char, style="bold green")
            elif val > max_val * 0.5:
                hourly_text.append(char, style="cyan")
            elif val > 0:
                hourly_text.append(char, style="dim cyan")
            else:
                hourly_text.append(char, style="dim")
        hourly_text.append("\n  ", style="dim")
        for h in range(24):
            if h % 3 == 0:
                hourly_text.append(f"{h:>1}", style="dim")
            else:
                hourly_text.append(" ", style="dim")

        con.print(Panel(hourly_text, title="Hourly Activity (keys + clicks)", border_style="yellow"))

    # -- Top apps table -------------------------------------------------------
    # Aggregate apps across all days
    app_totals: dict[str, dict] = {}
    for d in report.days:
        for app in d.top_apps:
            if app.process_name not in app_totals:
                app_totals[app.process_name] = {
                    "total_ms": 0, "keystrokes": 0, "clicks": 0,
                }
            app_totals[app.process_name]["total_ms"] += app.total_ms
            app_totals[app.process_name]["keystrokes"] += app.keystrokes
            app_totals[app.process_name]["clicks"] += app.clicks

    if app_totals:
        con.print()
        app_table = Table(title="Top Applications", border_style="magenta")
        app_table.add_column("Application", style="bold")
        app_table.add_column("Time", justify="right")
        app_table.add_column("Keys", justify="right")
        app_table.add_column("Clicks", justify="right")

        sorted_apps = sorted(app_totals.items(), key=lambda x: x[1]["total_ms"], reverse=True)
        for name, vals in sorted_apps[:10]:
            app_table.add_row(
                name,
                _format_duration(vals["total_ms"]),
                f"{vals['keystrokes']:,}",
                f"{vals['clicks']:,}",
            )

        con.print(app_table)

    con.print("\n[dim]Run 'keylog habits --days 30' for a longer view.[/]")
