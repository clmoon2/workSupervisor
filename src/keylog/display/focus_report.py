"""Focus session reports and history display."""
from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from keylog.focus.history import FocusTrends
from keylog.focus.monitor import FocusSessionSummary


def _score_color(score: float) -> str:
    if score >= 70:
        return "green"
    elif score >= 40:
        return "yellow"
    return "red"


def print_focus_summary(summary: FocusSessionSummary, console: Console) -> None:
    """Print end-of-session summary report."""
    color = _score_color(summary.avg_score)

    # Header
    console.print(Panel(
        Text.from_markup(
            f"[bold {color}]Session Complete -- Average Focus Score: {summary.avg_score:.0f}[/]\n"
            f"Duration: {summary.duration_minutes:.1f} min  |  "
            f"Min: {summary.min_score}  Max: {summary.max_score}"
        ),
        title="[bold]Focus Session Summary[/]",
        border_style=color,
    ))

    # Stats table
    table = Table(show_header=False, border_style="dim", padding=(0, 2))
    table.add_column("Metric", style="bold")
    table.add_column("Value", justify="right")

    table.add_row("Total alerts", str(summary.total_alerts))
    for atype, count in summary.alert_breakdown.items():
        label = atype.replace("_", " ").title()
        table.add_row(f"  {label}", str(count))
    table.add_row("Context switches", str(summary.total_switches))
    table.add_row("Time distracted", f"{summary.distracting_app_seconds:.0f}s")
    table.add_row("Time productive", f"{summary.productive_app_seconds:.0f}s")

    console.print(table)

    # Sparkline
    if summary.score_over_time:
        blocks = " ▁▂▃▄▅▆▇█"
        scores = [s for _, s in summary.score_over_time]
        width = min(60, len(scores))
        if len(scores) > width:
            step = len(scores) / width
            sampled = [scores[int(i * step)] for i in range(width)]
        else:
            sampled = scores
        spark = "".join(
            blocks[min(int(s / 100 * (len(blocks) - 1)), len(blocks) - 1)]
            for s in sampled
        )
        console.print(f"\n  Score over time: [{color}]{spark}[/]")

    # Verdict
    console.print()
    if summary.avg_score >= 70:
        console.print("[green bold]  Great session! You stayed focused.[/]")
    elif summary.avg_score >= 40:
        console.print("[yellow]  Decent session but room to improve. Try closing distracting apps.[/]")
    else:
        console.print("[red]  Rough session. Too scattered. Next time: close Steam/Discord first.[/]")
    console.print()


def print_focus_history(sessions, trends: FocusTrends | None, console: Console) -> None:
    """Print focus session history and trends."""
    if not sessions:
        console.print("[dim]No focus sessions recorded yet. Start one with: keylog focus start[/]")
        return

    # Session table
    table = Table(title="Focus Session History", border_style="blue")
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Date", style="dim")
    table.add_column("Duration")
    table.add_column("Avg Score", justify="right")
    table.add_column("Min", justify="right")
    table.add_column("Max", justify="right")
    table.add_column("Alerts", justify="right")

    for s in sessions:
        score = s.avg_score
        if score is None:
            score_str = "--"
            color = "dim"
        else:
            score_str = f"{score:.0f}"
            color = _score_color(score)

        date = s.start_time[:16] if s.start_time else "--"
        table.add_row(
            str(s.id),
            date,
            f"{s.duration_minutes}min",
            f"[{color}]{score_str}[/]",
            str(int(s.min_score)) if s.min_score is not None else "--",
            str(int(s.max_score)) if s.max_score is not None else "--",
            str(s.total_alerts),
        )

    console.print(table)

    # Trends
    if trends:
        console.print()
        trend_color = "green" if trends.improving else "red"
        trend_arrow = "improving" if trends.improving else "declining"

        console.print(Panel(
            Text.from_markup(
                f"[bold]Total sessions:[/] {trends.total_sessions}  |  "
                f"[bold]Total focus time:[/] {trends.total_focus_minutes:.0f} min\n"
                f"[bold]Average score:[/] [{_score_color(trends.avg_score)}]{trends.avg_score:.0f}[/]  |  "
                f"[bold]Best:[/] [green]{trends.best_score:.0f}[/]  |  "
                f"[bold]Worst:[/] [red]{trends.worst_score:.0f}[/]\n"
                f"[bold]Avg alerts/session:[/] {trends.avg_alerts_per_session:.1f}  |  "
                f"[bold]Distraction %:[/] {trends.avg_distracting_pct:.1f}%\n"
                f"[bold]Trend:[/] [{trend_color}]{trend_arrow}[/]"
            ),
            title="[bold]Focus Trends[/]",
            border_style="blue",
        ))
