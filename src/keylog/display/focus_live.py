"""Live terminal display for focus sessions."""
from __future__ import annotations

from rich.align import Align
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from keylog.focus.alerts import Alert
from keylog.focus.monitor import FocusMonitor
from keylog.focus.scorer import FocusSnapshot


def _score_color(score: int) -> str:
    if score >= 70:
        return "green"
    elif score >= 40:
        return "yellow"
    return "red"


def _score_bar(label: str, score: int, width: int = 20) -> Text:
    color = _score_color(score)
    filled = int(score / 100 * width)
    bar = "█" * filled + "░" * (width - filled)
    return Text.from_markup(f"  {label:.<20s} [{color}]{bar}[/] {score:>3d}")


def _sparkline(scores: list[int], width: int = 40) -> str:
    if not scores:
        return ""
    blocks = " ▁▂▃▄▅▆▇█"
    # Sample scores to fit width
    if len(scores) > width:
        step = len(scores) / width
        sampled = [scores[int(i * step)] for i in range(width)]
    else:
        sampled = scores

    chars = []
    for s in sampled:
        idx = min(int(s / 100 * (len(blocks) - 1)), len(blocks) - 1)
        chars.append(blocks[idx])
    return "".join(chars)


def build_display(
    monitor: FocusMonitor,
    snapshot: FocusSnapshot,
    recent_alerts: list[Alert],
) -> Panel:
    """Build the Rich renderable for one frame of the live display."""
    score = snapshot.score
    color = _score_color(score)
    elapsed = monitor.elapsed_minutes
    remaining = monitor.remaining_minutes
    duration = monitor.config.duration_minutes

    # Big score display
    score_text = Text(f" {score} ", style=f"bold {color} on default")
    score_text.stylize(f"bold {color}")

    # Timer
    elapsed_min = int(elapsed)
    elapsed_sec = int((elapsed - elapsed_min) * 60)
    remain_min = int(remaining)
    remain_sec = int((remaining - remain_min) * 60)
    timer_text = Text.from_markup(
        f"  Elapsed: [bold]{elapsed_min:02d}:{elapsed_sec:02d}[/]  |  "
        f"Remaining: [bold]{remain_min:02d}:{remain_sec:02d}[/]"
    )

    # Progress bar
    progress_pct = min(elapsed / duration, 1.0) if duration > 0 else 0
    progress_filled = int(progress_pct * 30)
    progress_bar = Text.from_markup(
        f"  [green]{'█' * progress_filled}[/][dim]{'░' * (30 - progress_filled)}[/] "
        f"{progress_pct * 100:.0f}%"
    )

    # Sub-scores
    sub_scores = Text("\n")
    sub_scores.append_text(_score_bar("Context switches", snapshot.switch_score))
    sub_scores.append("\n")
    sub_scores.append_text(_score_bar("Productivity", snapshot.productivity_score))
    sub_scores.append("\n")
    sub_scores.append_text(_score_bar("Focus block", snapshot.block_score))
    sub_scores.append("\n")
    sub_scores.append_text(_score_bar("Typing rhythm", snapshot.consistency_score))

    # Current app
    app_display = snapshot.current_app.replace(".exe", "")
    app_style = "red bold" if snapshot.is_distracting else "green"
    app_label = " DISTRACTING" if snapshot.is_distracting else ""
    current_app = Text.from_markup(
        f"\n  Current: [{app_style}]{app_display}{app_label}[/]  |  "
        f"Keystrokes/min: [bold]{snapshot.keystrokes_last_min}[/]  |  "
        f"Switches: [bold]{snapshot.switch_rate:.1f}[/]/min  |  "
        f"Block: [bold]{snapshot.focus_block_minutes:.1f}[/] min"
    )

    # Sparkline of score history
    all_scores = [s.score for s in monitor.snapshots]
    spark = _sparkline(all_scores)
    sparkline_text = Text.from_markup(f"\n  Score history: [{color}]{spark}[/]")

    # Alerts
    alert_lines = Text("\n")
    if recent_alerts:
        for a in recent_alerts[-5:]:
            alert_color = {
                "distraction": "red",
                "rapid_switch": "yellow",
                "score_drop": "red",
            }.get(a.alert_type, "white")
            alert_lines.append_text(
                Text.from_markup(f"  [{alert_color}]! {a.message}[/]\n")
            )
    else:
        alert_lines.append_text(Text.from_markup("  [dim]No alerts -- keep it up![/]\n"))

    # Assemble
    content = Group(
        Align.center(Text.from_markup(f"\n[bold {color}]FOCUS SCORE: {score}[/]\n")),
        timer_text,
        progress_bar,
        sub_scores,
        current_app,
        sparkline_text,
        Text.from_markup("\n  [bold]Alerts:[/]"),
        alert_lines,
    )

    return Panel(
        content,
        title="[bold]Focus Mode[/]",
        subtitle="[dim]Ctrl+C to end session[/]",
        border_style=color,
        padding=(0, 1),
    )


def run_focus_live(monitor: FocusMonitor, console: Console) -> None:
    """Run the live focus display loop."""
    import signal
    import time

    monitor.start_session()

    # Initial tick
    snapshot, alert = monitor.tick()
    display = build_display(monitor, snapshot, monitor.alerter.alerts)

    with Live(display, console=console, refresh_per_second=1, screen=False) as live:
        try:
            while not monitor.is_expired:
                time.sleep(monitor.config.poll_interval_sec)
                snapshot, alert = monitor.tick()
                display = build_display(monitor, snapshot, monitor.alerter.alerts)
                live.update(display)
        except KeyboardInterrupt:
            pass

    # Session ended
    summary = monitor.end_session()
    _print_session_summary(summary, console)


def _print_session_summary(summary, console: Console) -> None:
    """Print end-of-session summary."""
    from keylog.display.focus_report import print_focus_summary
    console.print()
    print_focus_summary(summary, console)
