"""CLI entry point -- all keylog subcommands."""
from __future__ import annotations

from pathlib import Path

import click
from rich.console import Console

from keylog.storage.database import DEFAULT_DB_PATH

console = Console()


@click.group()
@click.option("--db", type=click.Path(path_type=Path), default=DEFAULT_DB_PATH,
              help="Path to the SQLite database.", show_default=True)
@click.pass_context
def main(ctx: click.Context, db: Path) -> None:
    """keylog -- adaptive typing habit analyzer."""
    ctx.ensure_object(dict)
    ctx.obj["db_path"] = db


# -- Capture commands ---------------------------------------------------------

@main.command()
@click.pass_context
def capture(ctx: click.Context) -> None:
    """Start the keystroke capture daemon."""
    from keylog.capture.daemon import start

    db_path = ctx.obj["db_path"]
    status = start(db_path)

    if status.running:
        console.print(f"[green]Capture running[/] (PID {status.pid})")
    else:
        console.print("[red]Failed to start capture daemon.[/]")
        console.print("[dim]On WSL2, ensure Windows Python with pynput is installed:[/]")
        console.print("[dim]  pip install pynput  (in Windows Python)[/]")


@main.command()
def stop() -> None:
    """Stop the keystroke capture daemon."""
    from keylog.capture.daemon import stop as stop_daemon

    if stop_daemon():
        console.print("[green]Capture stopped.[/]")
    else:
        console.print("[yellow]No capture daemon running.[/]")


@main.command()
def status() -> None:
    """Show capture daemon status."""
    from keylog.capture.daemon import get_status

    s = get_status()
    if s.running:
        uptime = f"{s.uptime_seconds:.0f}s" if s.uptime_seconds else "unknown"
        console.print(f"[green]Running[/]  PID: {s.pid}  Uptime: {uptime}")
        console.print(f"  DB: {s.db_path}")
    else:
        console.print("[dim]Not running. Start with 'keylog capture'.[/]")


# -- Analysis commands --------------------------------------------------------

@main.command()
@click.option("--session", type=int, default=None, help="Analyze specific session ID.")
@click.option("--days", type=int, default=None, help="Analyze last N days.")
@click.option("--typing-only", is_flag=True, default=False,
              help="Filter out keystrokes from non-typing windows (games, etc).")
@click.pass_context
def analyze(ctx: click.Context, session: int | None, days: int | None, typing_only: bool) -> None:
    """Run analysis and print a detailed report."""
    import time

    from keylog.display.report import print_report
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    since_ms = None
    if days is not None:
        since_ms = (time.time() - days * 86400) * 1000

    print_report(db, console=console, session_id=session, since_ms=since_ms, typing_only=typing_only)
    db.close()


@main.command()
@click.option("--days", type=int, default=7, help="Number of days to analyze.")
@click.pass_context
def habits(ctx: click.Context, days: int) -> None:
    """Show computer usage habits over time."""
    from keylog.display.habits_report import print_habits_report
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    print_habits_report(db, console=console, days=days)
    db.close()


@main.command()
@click.pass_context
def dashboard(ctx: click.Context) -> None:
    """Open the interactive TUI dashboard."""
    from keylog.display.dashboard import run_dashboard
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    run_dashboard(db)
    db.close()


@main.command()
@click.option("--session", type=int, default=None, help="Show history for specific session.")
@click.option("--limit", type=int, default=20, help="Number of sessions to show.")
@click.pass_context
def history(ctx: click.Context, session: int | None, limit: int) -> None:
    """Show session history and progress over time."""
    from rich.table import Table

    from keylog.analysis.metrics import compute_accuracy, compute_wpm
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    sessions = db.get_sessions(limit=limit)

    if not sessions:
        console.print("[dim]No sessions found.[/]")
        db.close()
        return

    table = Table(title="Session History", border_style="blue")
    table.add_column("ID", justify="right")
    table.add_column("Start", style="dim")
    table.add_column("Duration")
    table.add_column("Keys", justify="right")
    table.add_column("WPM", justify="right")
    table.add_column("Accuracy", justify="right")
    table.add_column("Context")

    for s in sessions:
        wpm = compute_wpm(db, session_id=s["id"])
        acc = compute_accuracy(db, session_id=s["id"])

        # Duration
        start = s["start_time"]
        end = s["end_time"]
        if start and end:
            from datetime import datetime
            try:
                dt_start = datetime.fromisoformat(start)
                dt_end = datetime.fromisoformat(end)
                dur = dt_end - dt_start
                dur_str = f"{dur.total_seconds():.0f}s"
            except ValueError:
                dur_str = "--"
        else:
            dur_str = "active" if not end else "--"

        table.add_row(
            str(s["id"]),
            start[:19] if start else "--",
            dur_str,
            str(s["total_keystrokes"]),
            f"{wpm:.0f}" if wpm > 0 else "--",
            f"{acc:.1f}%" if acc < 100 else "--",
            s.get("context") or "",
        )

    console.print(table)
    db.close()


# -- Practice commands --------------------------------------------------------

@main.command()
@click.option("--keys", type=str, default=None,
              help="Comma-separated keys to target (e.g. 'q,z,x').")
@click.option("--words", type=int, default=50, help="Number of words to practice.")
@click.option("--drill", is_flag=True, help="Use drill mode (nonsense words for pure key practice).")
@click.pass_context
def practice(ctx: click.Context, keys: str | None, words: int, drill: bool) -> None:
    """Start an adaptive practice session."""
    from keylog.practice.session import run_practice
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])

    target_keys = None
    if keys:
        target_keys = [k.strip() for k in keys.split(",")]

    run_practice(db=db, target_keys=target_keys, word_count=words, drill_mode=drill)
    db.close()


# -- Utility commands ---------------------------------------------------------

@main.command()
@click.option("--format", "fmt", type=click.Choice(["csv", "json"]), default="json")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.pass_context
def export(ctx: click.Context, fmt: str, output: Path | None) -> None:
    """Export keystroke data."""
    import json as json_mod

    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    events = db.get_press_events()
    db.close()

    if not events:
        console.print("[dim]No data to export.[/]")
        return

    if fmt == "json":
        data = json_mod.dumps(events, indent=2)
    else:
        lines = ["session_id,key,key_code,event_type,timestamp_ms"]
        for e in events:
            lines.append(f"{e['session_id']},{e['key']},{e['key_code']},{e['event_type']},{e['timestamp_ms']}")
        data = "\n".join(lines)

    if output:
        output.write_text(data)
        console.print(f"[green]Exported {len(events)} events to {output}[/]")
    else:
        console.print(data)


# -- Window management --------------------------------------------------------

@main.group()
def windows() -> None:
    """Manage active window detection and filtering rules."""
    pass


@windows.command(name="list")
@click.option("--days", type=int, default=7, help="Show windows from last N days.")
@click.pass_context
def windows_list(ctx: click.Context, days: int) -> None:
    """Show detected windows and time spent in each."""
    import time

    from rich.table import Table

    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    since_ms = (time.time() - days * 86400) * 1000
    summary = db.get_window_summary(since_ms=since_ms)
    rules = {r["pattern"]: r for r in db.get_window_rules()}

    if not summary:
        console.print("[dim]No window activity recorded yet. Start capture to begin tracking.[/]")
        db.close()
        return

    table = Table(title=f"Window Activity (last {days} days)", border_style="blue")
    table.add_column("Process", style="bold")
    table.add_column("Time", justify="right")
    table.add_column("Segments", justify="right")
    table.add_column("Status")

    for row in summary:
        name = row["process_name"] or "(unknown)"
        total_s = row["total_ms"] / 1000
        if total_s >= 3600:
            time_str = f"{total_s / 3600:.1f}h"
        elif total_s >= 60:
            time_str = f"{total_s / 60:.0f}m"
        else:
            time_str = f"{total_s:.0f}s"

        # Check if there's a rule for this process
        status = ""
        for pattern, rule in rules.items():
            if pattern.lower() in name.lower():
                status = "[green]typing[/]" if rule["is_typing"] else "[red]excluded[/]"
                break

        table.add_row(name, time_str, str(row["segments"]), status)

    console.print(table)
    console.print()
    console.print("[dim]Mark a process with: keylog windows mark <pattern> --exclude[/]")
    db.close()


@windows.command(name="mark")
@click.argument("pattern")
@click.option("--exclude", is_flag=True, help="Mark as non-typing (games, etc).")
@click.option("--include", is_flag=True, help="Mark as typing context.")
@click.option("--field", type=click.Choice(["process_name", "window_title"]),
              default="process_name", help="Which field to match against.")
@click.pass_context
def windows_mark(ctx: click.Context, pattern: str, exclude: bool, include: bool, field: str) -> None:
    """Add a window rule. Pattern is a substring match."""
    from keylog.storage.database import Database

    if not exclude and not include:
        console.print("[red]Specify --exclude or --include[/]")
        return

    db = Database(path=ctx.obj["db_path"])
    is_typing = include or not exclude
    db.add_window_rule(pattern=pattern, is_typing=is_typing, match_field=field)

    label = "[green]typing[/]" if is_typing else "[red]excluded[/]"
    console.print(f"Rule added: {field} contains '{pattern}' -> {label}")
    db.close()


@windows.command(name="unmark")
@click.argument("pattern")
@click.pass_context
def windows_unmark(ctx: click.Context, pattern: str) -> None:
    """Remove a window rule."""
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    if db.remove_window_rule(pattern):
        console.print(f"Rule removed: '{pattern}'")
    else:
        console.print(f"[yellow]No rule found for '{pattern}'[/]")
    db.close()


@windows.command(name="rules")
@click.pass_context
def windows_rules(ctx: click.Context) -> None:
    """Show current window filtering rules."""
    from rich.table import Table

    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    rules = db.get_window_rules()

    if not rules:
        console.print("[dim]No rules configured. Use 'keylog windows mark' to add rules.[/]")
        db.close()
        return

    table = Table(title="Window Rules", border_style="blue")
    table.add_column("Pattern", style="bold")
    table.add_column("Field")
    table.add_column("Status")

    for r in rules:
        status = "[green]typing[/]" if r["is_typing"] else "[red]excluded[/]"
        table.add_row(r["pattern"], r["match_field"], status)

    console.print(table)
    db.close()


# -- Focus mode ---------------------------------------------------------------

@main.group()
def focus() -> None:
    """Focus mode -- track concentration and get scatterbrain alerts."""
    pass


@focus.command()
@click.option("--duration", "-d", type=int, default=25,
              help="Session length in minutes (default 25).")
@click.option("--threshold", type=int, default=40,
              help="Alert when score drops below this (default 40).")
@click.option("--no-alerts", is_flag=True, help="Disable desktop notifications.")
@click.pass_context
def start(ctx: click.Context, duration: int, threshold: int, no_alerts: bool) -> None:
    """Start a timed focus session with live scoring."""
    from keylog.display.focus_live import run_focus_live
    from keylog.focus.config import FocusConfig
    from keylog.focus.monitor import FocusMonitor
    from keylog.storage.database import Database

    config = FocusConfig.load()
    config.duration_minutes = duration
    config.score_threshold = threshold
    config.enable_notifications = not no_alerts

    db = Database(path=ctx.obj["db_path"])
    monitor = FocusMonitor(db, config)

    console.print(f"[bold green]Starting {duration}-minute focus session[/]")
    console.print(f"[dim]Score threshold: {threshold}  |  Notifications: {'on' if not no_alerts else 'off'}[/]")
    console.print(f"[dim]Distracting apps: {', '.join(config.distracting_apps[:5])}...[/]")
    console.print()

    run_focus_live(monitor, console)
    db.close()


@focus.command(name="score")
@click.pass_context
def focus_score(ctx: click.Context) -> None:
    """Show your current focus score (one-shot, no session)."""
    from keylog.focus.config import FocusConfig
    from keylog.focus.scorer import FocusScorer
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    config = FocusConfig.load()
    scorer = FocusScorer(db, config)
    snap = scorer.compute()

    color = "green" if snap.score >= 70 else "yellow" if snap.score >= 40 else "red"
    app = snap.current_app.replace(".exe", "")

    console.print(f"[bold {color}]Focus Score: {snap.score}[/]")
    console.print(f"  Switches: {snap.switch_rate:.1f}/min (score: {snap.switch_score})")
    console.print(f"  Productivity: {snap.productive_ratio:.0%} (score: {snap.productivity_score})")
    console.print(f"  Focus block: {snap.focus_block_minutes:.1f} min (score: {snap.block_score})")
    console.print(f"  Typing rhythm: CV={snap.typing_cv:.2f} (score: {snap.consistency_score})")
    console.print(f"  Current app: [{color}]{app}[/]{'  DISTRACTING' if snap.is_distracting else ''}")

    db.close()


@focus.command(name="history")
@click.option("--limit", type=int, default=20, help="Number of sessions to show.")
@click.pass_context
def focus_history(ctx: click.Context, limit: int) -> None:
    """Show focus session history and trends."""
    from keylog.display.focus_report import print_focus_history
    from keylog.focus.history import compute_focus_trends, get_focus_history
    from keylog.storage.database import Database

    db = Database(path=ctx.obj["db_path"])
    sessions = get_focus_history(db, limit=limit)
    trends = compute_focus_trends(db)
    print_focus_history(sessions, trends, console)
    db.close()


@focus.command(name="watch")
@click.option("--poll", type=float, default=10.0, help="Poll interval in seconds.")
@click.pass_context
def focus_watch(ctx: click.Context, poll: float) -> None:
    """Start the background focus watchdog (runs silently, sends notifications)."""
    from keylog.focus.watchdog import is_watchdog_running, run_watchdog

    if is_watchdog_running():
        console.print("[yellow]Focus watchdog is already running.[/]")
        return

    db_path = ctx.obj["db_path"]
    console.print(f"[green]Starting focus watchdog[/] (poll every {poll}s)")
    console.print("[dim]You'll get Windows notifications when you're being scatterbrained.[/]")
    console.print("[dim]Run 'keylog focus watch-stop' to stop it.[/]")

    # Fork into background
    import os
    import subprocess
    import sys

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m", "keylog.focus.watchdog",
            "--db-path", str(db_path),
            "--poll", str(poll),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    console.print(f"[green]Watchdog started[/] (PID {proc.pid})")


@focus.command(name="watch-stop")
def focus_watch_stop() -> None:
    """Stop the background focus watchdog."""
    from keylog.focus.watchdog import stop_watchdog

    if stop_watchdog():
        console.print("[green]Focus watchdog stopped.[/]")
    else:
        console.print("[yellow]No focus watchdog running.[/]")


@focus.command(name="status")
@click.pass_context
def focus_status(ctx: click.Context) -> None:
    """Show focus watchdog status and current score."""
    import json

    from keylog.focus.watchdog import WATCHDOG_PID_FILE, is_watchdog_running

    data_dir = WATCHDOG_PID_FILE.parent

    if is_watchdog_running():
        pid = WATCHDOG_PID_FILE.read_text().strip()
        console.print(f"[green]Watchdog running[/] (PID {pid})")

        status_file = data_dir / "watchdog_status.json"
        if status_file.exists():
            status = json.loads(status_file.read_text())
            score = status["score"]
            color = "green" if score >= 70 else "yellow" if score >= 40 else "red"
            app = status["current_app"].replace(".exe", "")
            console.print(f"  Score: [{color}]{score}[/]")
            console.print(f"  App: {app}{'  [red]DISTRACTING[/]' if status['is_distracting'] else ''}")
            console.print(f"  Switches: {status['switch_rate']}/min")
            console.print(f"  Focus block: {status['focus_block_minutes']} min")
            console.print(f"  Keystrokes/min: {status['keystrokes_last_min']}")
    else:
        console.print("[dim]Watchdog not running. Start with: keylog focus watch[/]")


@focus.command(name="config")
@click.pass_context
def focus_config(ctx: click.Context) -> None:
    """Show current focus mode configuration."""
    from keylog.focus.config import DEFAULT_CONFIG_PATH, FocusConfig

    config = FocusConfig.load()
    console.print("[bold]Focus Mode Config[/]")
    console.print(f"  Duration: {config.duration_minutes} min")
    console.print(f"  Break: {config.break_minutes} min")
    console.print(f"  Score threshold: {config.score_threshold}")
    console.print(f"  Switch alert: {config.switch_alert_count} switches in {config.switch_alert_window_sec}s")
    console.print(f"  Poll interval: {config.poll_interval_sec}s")
    console.print(f"  Notifications: {'on' if config.enable_notifications else 'off'}")
    console.print(f"\n[bold]Distracting apps:[/] {', '.join(config.distracting_apps)}")
    console.print(f"[bold]Distracting titles:[/] {', '.join(config.distracting_titles)}")
    console.print(f"[bold]Productive apps:[/] {', '.join(config.productive_apps)}")
    console.print(f"\n[dim]Config file: {DEFAULT_CONFIG_PATH}[/]")


@focus.command(name="distract")
@click.argument("apps", nargs=-1, required=True)
@click.option("--remove", is_flag=True, help="Remove apps from the distracting list.")
@click.pass_context
def focus_distract(ctx: click.Context, apps: tuple[str, ...], remove: bool) -> None:
    """Add or remove apps from the distracting apps list."""
    from keylog.focus.config import FocusConfig

    config = FocusConfig.load()
    for app in apps:
        app_lower = app.lower()
        if remove:
            config.distracting_apps = [a for a in config.distracting_apps if a.lower() != app_lower]
            console.print(f"[green]Removed '{app}' from distracting list[/]")
        else:
            if app_lower not in [a.lower() for a in config.distracting_apps]:
                config.distracting_apps.append(app_lower)
            console.print(f"[red]Added '{app}' to distracting list[/]")
    config.save()


@focus.command(name="productive")
@click.argument("apps", nargs=-1, required=True)
@click.option("--remove", is_flag=True, help="Remove apps from the productive list.")
@click.pass_context
def focus_productive(ctx: click.Context, apps: tuple[str, ...], remove: bool) -> None:
    """Add or remove apps from the productive apps list."""
    from keylog.focus.config import FocusConfig

    config = FocusConfig.load()
    for app in apps:
        app_lower = app.lower()
        if remove:
            config.productive_apps = [a for a in config.productive_apps if a.lower() != app_lower]
            console.print(f"[yellow]Removed '{app}' from productive list[/]")
        else:
            if app_lower not in [a.lower() for a in config.productive_apps]:
                config.productive_apps.append(app_lower)
            console.print(f"[green]Added '{app}' to productive list[/]")
    config.save()


if __name__ == "__main__":
    main()
