"""Textual TUI dashboard for real-time typing analytics."""
from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Static
from rich.text import Text

from keylog.analysis.bigrams import compute_bigram_metrics
from keylog.analysis.errors import analyze_errors
from keylog.analysis.fingers import Finger, compute_finger_stats
from keylog.analysis.metrics import compute_accuracy, compute_key_metrics, compute_wpm
from keylog.analysis.recommendations import generate_recommendations
from keylog.display.heatmap import render_heatmap
from keylog.storage.database import Database


class StatsPanel(Static):
    """Top-level stats: WPM, accuracy, total keystrokes."""

    def __init__(self, db: Database, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.db = db

    def on_mount(self) -> None:
        self.refresh_stats()

    def refresh_stats(self) -> None:
        wpm = compute_wpm(self.db)
        accuracy = compute_accuracy(self.db)
        total = self.db.get_total_keystrokes()
        sessions = len(self.db.get_sessions(limit=500))

        text = Text()
        text.append("  WPM: ", style="dim")
        text.append(f"{wpm:.1f}", style="bold cyan")
        text.append("    Accuracy: ", style="dim")
        acc_style = "bold green" if accuracy > 95 else "bold yellow" if accuracy > 90 else "bold red"
        text.append(f"{accuracy:.1f}%", style=acc_style)
        text.append("    Keys: ", style="dim")
        text.append(f"{total:,}", style="bold")
        text.append("    Sessions: ", style="dim")
        text.append(str(sessions), style="bold")

        self.update(text)


class HeatmapPanel(Static):
    """Keyboard heatmap visualization."""

    def __init__(self, db: Database, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.db = db
        self._mode = "speed"

    def on_mount(self) -> None:
        self.refresh_heatmap()

    def refresh_heatmap(self) -> None:
        key_metrics = compute_key_metrics(self.db)
        if key_metrics:
            self.update(render_heatmap(key_metrics, mode=self._mode))
        else:
            self.update(Text("No data yet -- start typing!", style="dim"))

    def toggle_mode(self) -> None:
        self._mode = "accuracy" if self._mode == "speed" else "speed"
        self.refresh_heatmap()


class RecommendationsPanel(Static):
    """Improvement recommendations."""

    def __init__(self, db: Database, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.db = db

    def on_mount(self) -> None:
        self.refresh_recs()

    def refresh_recs(self) -> None:
        recs = generate_recommendations(self.db, max_recs=5)
        text = Text()
        for r in recs:
            text.append(f" {r.priority}. ", style="bold yellow")
            text.append(f"{r.title}", style="bold")
            text.append(f" -- {r.detail}\n")

        self.update(text if text.plain.strip() else Text("Collecting data...", style="dim"))


class DashboardApp(App):
    """Full-screen typing analytics dashboard."""

    CSS = """\
    Screen {
        layout: vertical;
    }
    #stats {
        height: 3;
        border: solid $primary;
        padding: 0 1;
    }
    #heatmap {
        height: 10;
        border: solid $success;
        padding: 0 1;
    }
    #tables {
        height: 1fr;
    }
    #tables > * {
        width: 1fr;
    }
    #keys-table {
        border: solid $error;
    }
    #bigrams-table {
        border: solid $warning;
    }
    #recs {
        height: auto;
        max-height: 10;
        border: solid $warning;
        padding: 0 1;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("h", "toggle_heatmap", "Toggle Heatmap Mode"),
    ]

    def __init__(self, db: Database, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.db = db

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StatsPanel(self.db, id="stats")
        yield HeatmapPanel(self.db, id="heatmap")
        with Horizontal(id="tables"):
            yield DataTable(id="keys-table")
            yield DataTable(id="bigrams-table")
        yield RecommendationsPanel(self.db, id="recs")
        yield Footer()

    def on_mount(self) -> None:
        self._populate_keys_table()
        self._populate_bigrams_table()

    def _populate_keys_table(self) -> None:
        table = self.query_one("#keys-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Key", "Median", "P95", "Acc%", "Score", "n")

        metrics = compute_key_metrics(self.db)
        for m in metrics[:15]:
            table.add_row(
                m.key,
                f"{m.median_latency_ms:.0f}ms",
                f"{m.p95_latency_ms:.0f}ms",
                f"{(1-m.error_rate)*100:.1f}%",
                f"{m.overall_score:.2f}",
                str(m.count),
            )

    def _populate_bigrams_table(self) -> None:
        table = self.query_one("#bigrams-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Pair", "Median", "Type", "n")

        bigrams = compute_bigram_metrics(self.db)
        for b in bigrams[:15]:
            table.add_row(
                b.pair,
                f"{b.median_latency_ms:.0f}ms",
                b.transition_type,
                str(b.count),
            )

    def action_refresh(self) -> None:
        self.query_one(StatsPanel).refresh_stats()
        self.query_one(HeatmapPanel).refresh_heatmap()
        self.query_one(RecommendationsPanel).refresh_recs()
        self._populate_keys_table()
        self._populate_bigrams_table()

    def action_toggle_heatmap(self) -> None:
        self.query_one(HeatmapPanel).toggle_mode()


def run_dashboard(db: Database) -> None:
    app = DashboardApp(db)
    app.run()
