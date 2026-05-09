"""Text report generation for `keylog analyze`."""
from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from keylog.analysis.bigrams import compute_bigram_metrics
from keylog.analysis.errors import analyze_errors, find_hesitations
from keylog.analysis.fingers import Finger, compute_finger_stats
from keylog.analysis.metrics import compute_accuracy, compute_key_metrics, compute_wpm
from keylog.analysis.recommendations import generate_recommendations
from keylog.display.heatmap import render_heatmap
from keylog.storage.database import Database


def print_report(
    db: Database,
    console: Console | None = None,
    session_id: int | None = None,
    since_ms: float | None = None,
    typing_only: bool = False,
) -> None:
    """Print a full typing analysis report to the terminal."""
    con = console or Console()

    key_metrics = compute_key_metrics(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    bigram_metrics = compute_bigram_metrics(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    error_summary = analyze_errors(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    wpm = compute_wpm(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    accuracy = compute_accuracy(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    recs = generate_recommendations(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)

    if not key_metrics:
        con.print("[yellow]Not enough data for analysis. Start capturing with 'keylog capture'.[/]")
        return

    # -- Header stats ---------------------------------------------------------
    total_keys = sum(m.count for m in key_metrics)
    sessions = db.get_sessions(limit=100)
    session_count = len(sessions)

    header = Text()
    header.append(f"  WPM: {wpm:.1f}", style="bold cyan")
    header.append(f"    Accuracy: {accuracy:.1f}%", style="bold green" if accuracy > 95 else "bold yellow")
    header.append(f"    Keystrokes: {total_keys:,}", style="bold")
    header.append(f"    Sessions: {session_count}", style="bold")

    con.print(Panel(header, title="Typing Analysis", border_style="blue"))

    # -- Keyboard heatmap -----------------------------------------------------
    con.print()
    heatmap = render_heatmap(key_metrics, mode="speed")
    con.print(Panel(heatmap, title="Speed Heatmap", border_style="green"))

    # -- Weakest keys table ---------------------------------------------------
    con.print()
    key_table = Table(title="Weakest Keys (worst first)", border_style="red")
    key_table.add_column("Key", style="bold", justify="center")
    key_table.add_column("Median (ms)", justify="right")
    key_table.add_column("P95 (ms)", justify="right")
    key_table.add_column("Accuracy", justify="right")
    key_table.add_column("Consistency", justify="right")
    key_table.add_column("Count", justify="right")
    key_table.add_column("Score", justify="right")

    for m in key_metrics[:10]:
        acc_style = "green" if m.error_rate < 0.03 else "yellow" if m.error_rate < 0.06 else "red"
        key_table.add_row(
            m.key,
            f"{m.median_latency_ms:.0f}",
            f"{m.p95_latency_ms:.0f}",
            f"[{acc_style}]{(1-m.error_rate)*100:.1f}%[/]",
            f"{m.consistency:.2f}",
            str(m.count),
            f"{m.overall_score:.2f}",
        )

    con.print(key_table)

    # -- Slowest bigrams table ------------------------------------------------
    if bigram_metrics:
        con.print()
        bg_table = Table(title="Slowest Bigrams", border_style="magenta")
        bg_table.add_column("Pair", style="bold", justify="center")
        bg_table.add_column("Median (ms)", justify="right")
        bg_table.add_column("P95 (ms)", justify="right")
        bg_table.add_column("Type", justify="center")
        bg_table.add_column("Count", justify="right")

        for b in bigram_metrics[:10]:
            type_style = "red" if b.same_finger else "yellow" if b.same_hand else "green"
            bg_table.add_row(
                b.pair,
                f"{b.median_latency_ms:.0f}",
                f"{b.p95_latency_ms:.0f}",
                f"[{type_style}]{b.transition_type}[/]",
                str(b.count),
            )

        con.print(bg_table)

    # -- Finger stats ---------------------------------------------------------
    total_presses = sum(m.count for m in key_metrics)
    key_dicts = [m.to_dict() for m in key_metrics]
    finger_stats = compute_finger_stats(key_dicts, total_presses)

    if finger_stats:
        con.print()
        fg_table = Table(title="Finger Performance", border_style="cyan")
        fg_table.add_column("Finger", style="bold")
        fg_table.add_column("Load %", justify="right")
        fg_table.add_column("Avg Speed (ms)", justify="right")
        fg_table.add_column("Error Rate", justify="right")

        for f in finger_stats:
            if f.finger == Finger.THUMB:
                continue
            err_style = "green" if f.error_rate < 0.03 else "yellow" if f.error_rate < 0.06 else "red"
            fg_table.add_row(
                f.name,
                f"{f.load_pct:.1f}%",
                f"{f.avg_latency_ms:.0f}",
                f"[{err_style}]{f.error_rate*100:.1f}%[/]",
            )

        con.print(fg_table)

    # -- Recommendations ------------------------------------------------------
    if recs:
        con.print()
        rec_text = Text()
        for r in recs:
            rec_text.append(f"  {r.priority}. ", style="bold yellow")
            rec_text.append(f"{r.title}\n", style="bold")
            rec_text.append(f"     {r.detail}\n\n")

        con.print(Panel(rec_text, title="Recommendations", border_style="yellow"))

    con.print("\n[dim]Run 'keylog practice' for an adaptive training session.[/]")
