"""Live practice session with real-time WPM and accuracy tracking."""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from keylog.analysis.recommendations import get_practice_keys
from keylog.practice.generator import generate_drill_text, generate_practice_text
from keylog.storage.database import Database


@dataclass
class PracticeStats:
    total_chars: int = 0
    correct_chars: int = 0
    errors: int = 0
    start_time: float = 0.0
    key_times: list[float] = field(default_factory=list)
    per_key_errors: dict[str, int] = field(default_factory=dict)
    per_key_times: dict[str, list[float]] = field(default_factory=dict)

    @property
    def elapsed_seconds(self) -> float:
        if self.start_time == 0:
            return 0.0
        return time.time() - self.start_time

    @property
    def wpm(self) -> float:
        elapsed_min = self.elapsed_seconds / 60
        if elapsed_min == 0:
            return 0.0
        return (self.correct_chars / 5) / elapsed_min

    @property
    def accuracy(self) -> float:
        if self.total_chars == 0:
            return 100.0
        return (self.correct_chars / self.total_chars) * 100

    @property
    def raw_wpm(self) -> float:
        elapsed_min = self.elapsed_seconds / 60
        if elapsed_min == 0:
            return 0.0
        return (self.total_chars / 5) / elapsed_min


def _render_practice_display(
    target: str,
    typed: list[str],
    stats: PracticeStats,
    cursor_pos: int,
) -> Text:
    """Render the practice text with color-coded characters."""
    output = Text()

    # Stats line
    output.append("  WPM: ", style="dim")
    output.append(f"{stats.wpm:.0f}", style="bold cyan")
    output.append("  Raw: ", style="dim")
    output.append(f"{stats.raw_wpm:.0f}", style="cyan")
    output.append("  Accuracy: ", style="dim")
    acc_style = "bold green" if stats.accuracy > 95 else "bold yellow" if stats.accuracy > 90 else "bold red"
    output.append(f"{stats.accuracy:.1f}%", style=acc_style)
    output.append("  Errors: ", style="dim")
    output.append(str(stats.errors), style="bold red" if stats.errors > 0 else "dim")
    output.append(f"  Time: {stats.elapsed_seconds:.0f}s", style="dim")
    output.append("\n\n")

    # Practice text with coloring
    for i, ch in enumerate(target):
        if i < len(typed):
            if typed[i] == ch:
                output.append(ch, style="bold green")
            else:
                # Show what should have been typed
                display = ch if ch != " " else "_"
                output.append(display, style="bold red on dark_red")
        elif i == cursor_pos:
            output.append(ch, style="bold underline white on blue")
        else:
            output.append(ch, style="dim")

    return output


def run_practice(
    db: Database | None = None,
    target_keys: list[str] | None = None,
    word_count: int = 50,
    drill_mode: bool = False,
) -> PracticeStats:
    """Run an interactive practice session.

    Returns stats when complete or user quits (Ctrl+C).
    """
    console = Console()

    # Determine what to practice
    weak_keys = target_keys
    if not weak_keys and db is not None:
        weak_keys = get_practice_keys(db, count=8)

    # Generate text
    if drill_mode and weak_keys:
        target = generate_drill_text(weak_keys, length=word_count)
        mode_label = f"Drill Mode -- targeting: {', '.join(weak_keys)}"
    elif weak_keys:
        target = generate_practice_text(weak_keys=weak_keys, word_count=word_count)
        mode_label = f"Adaptive Practice -- weak keys: {', '.join(weak_keys)}"
    else:
        target = generate_practice_text(word_count=word_count)
        mode_label = "General Practice"

    stats = PracticeStats()
    typed: list[str] = []
    cursor_pos = 0
    last_key_time = 0.0

    console.print(Panel(
        f"  {mode_label}\n"
        "  Type the text below. Press Ctrl+C to quit.\n",
        title="Practice Session",
        border_style="blue",
    ))

    # We need raw terminal input for character-by-character capture
    try:
        import tty
        import termios

        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        tty.setcbreak(fd)

        with Live(
            _render_practice_display(target, typed, stats, cursor_pos),
            console=console,
            refresh_per_second=10,
            transient=False,
        ) as live:
            while cursor_pos < len(target):
                ch = sys.stdin.read(1)

                # Ctrl+C
                if ch == "\x03":
                    break

                now = time.time()

                if stats.start_time == 0:
                    stats.start_time = now

                stats.total_chars += 1

                expected = target[cursor_pos]

                if ch == expected:
                    stats.correct_chars += 1
                    typed.append(ch)
                    cursor_pos += 1

                    # Track per-key timing
                    if last_key_time > 0:
                        dt = (now - last_key_time) * 1000
                        stats.key_times.append(dt)
                        stats.per_key_times.setdefault(ch, []).append(dt)
                elif ch == "\x7f" or ch == "\x08":
                    # Backspace
                    if typed:
                        typed.pop()
                        cursor_pos = max(0, cursor_pos - 1)
                    stats.errors += 1
                else:
                    stats.errors += 1
                    typed.append(ch)
                    cursor_pos += 1
                    stats.per_key_errors[expected] = stats.per_key_errors.get(expected, 0) + 1

                last_key_time = now
                live.update(_render_practice_display(target, typed, stats, cursor_pos))

    except ImportError:
        console.print("[red]Practice mode requires a Unix terminal (tty/termios).[/]")
        return stats
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        except Exception:
            pass

    # Print results
    console.print()
    _print_results(console, stats)

    return stats


def _print_results(console: Console, stats: PracticeStats) -> None:
    """Print end-of-session summary."""
    result = Text()
    result.append("\n  Session Complete!\n\n", style="bold green")
    result.append(f"  Final WPM: {stats.wpm:.1f}\n", style="bold cyan")
    result.append(f"  Raw WPM:   {stats.raw_wpm:.1f}\n", style="cyan")
    result.append(f"  Accuracy:  {stats.accuracy:.1f}%\n", style="bold")
    result.append(f"  Errors:    {stats.errors}\n", style="bold")
    result.append(f"  Time:      {stats.elapsed_seconds:.1f}s\n", style="bold")

    if stats.per_key_errors:
        result.append("\n  Most mistyped keys:\n", style="bold yellow")
        sorted_errors = sorted(stats.per_key_errors.items(), key=lambda x: x[1], reverse=True)
        for key, count in sorted_errors[:5]:
            result.append(f"    '{key}': {count} errors\n", style="red")

    console.print(Panel(result, title="Results", border_style="green"))
