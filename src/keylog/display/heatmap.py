"""Terminal keyboard heatmap using Rich markup."""
from __future__ import annotations

from rich.text import Text

from keylog.analysis.metrics import KeyMetrics

# Physical keyboard layout (ANSI QWERTY)
ROWS = [
    (0, ["`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "="]),
    (1, ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "[", "]", "\\"]),
    (2, ["a", "s", "d", "f", "g", "h", "j", "k", "l", ";", "'"]),
    (3, ["z", "x", "c", "v", "b", "n", "m", ",", ".", "/"]),
]

# Indentation per row to match staggered keyboard
ROW_INDENT = {0: "", 1: " ", 2: "  ", 3: "   "}


def _score_to_rgb(score: float, low: float, high: float) -> tuple[int, int, int]:
    """Map a score to a red-yellow-green gradient.

    low = worst (red), high = best (green).
    """
    if high == low:
        return (128, 128, 128)

    t = max(0.0, min(1.0, (score - low) / (high - low)))

    if t < 0.5:
        # Red to yellow
        r = 255
        g = int(255 * (t * 2))
    else:
        # Yellow to green
        r = int(255 * (1 - (t - 0.5) * 2))
        g = 255

    return (r, g, 0)


def render_heatmap(
    key_metrics: list[KeyMetrics],
    mode: str = "speed",
) -> Text:
    """Render a colored keyboard heatmap.

    mode: "speed" (color by median latency) or "accuracy" (color by error rate)
    """
    metrics_map = {m.key: m for m in key_metrics}

    # Determine score range for normalization
    if mode == "accuracy":
        scores = {k: (1.0 - m.error_rate) for k, m in metrics_map.items()}
    else:
        scores = {k: m.speed_score for k, m in metrics_map.items()}

    if scores:
        lo, hi = min(scores.values()), max(scores.values())
    else:
        lo, hi = 0.0, 1.0

    text = Text()
    text.append("  Keyboard Heatmap", style="bold underline")
    mode_label = "speed" if mode == "speed" else "accuracy"
    text.append(f"  ({mode_label})\n\n")

    for row_idx, keys in ROWS:
        indent = ROW_INDENT[row_idx]
        text.append(indent)

        for key in keys:
            display = f" {key} " if len(key) == 1 else f" {key}"

            if key in scores:
                r, g, b = _score_to_rgb(scores[key], lo, hi)
                text.append(display, style=f"bold rgb({r},{g},{b})")
            else:
                text.append(display, style="dim")

        text.append("\n")

    # Legend
    text.append("\n  ")
    r1, g1, b1 = _score_to_rgb(lo, lo, hi)
    text.append(" slow ", style=f"rgb({r1},{g1},{b1})")
    text.append(" --- ")
    r2, g2, b2 = _score_to_rgb((lo + hi) / 2, lo, hi)
    text.append(" mid ", style=f"rgb({r2},{g2},{b2})")
    text.append(" --- ")
    r3, g3, b3 = _score_to_rgb(hi, lo, hi)
    text.append(" fast ", style=f"rgb({r3},{g3},{b3})")

    return text


def render_mini_heatmap(key_metrics: list[KeyMetrics], width: int = 50) -> str:
    """Compact single-line heatmap for quick glance. Returns plain string."""
    metrics_map = {m.key: m for m in key_metrics}
    chars = "qwertyuiopasdfghjklzxcvbnm"
    blocks = " ░▒▓█"

    if not metrics_map:
        return "No data"

    scores = {k: m.speed_score for k, m in metrics_map.items() if k in chars}
    if not scores:
        return "No letter data"

    lo, hi = min(scores.values()), max(scores.values())

    result = []
    for c in chars:
        if c in scores:
            t = (scores[c] - lo) / (hi - lo) if hi != lo else 0.5
            idx = min(int(t * (len(blocks) - 1)), len(blocks) - 1)
            result.append(blocks[idx])
        else:
            result.append(" ")

    return "".join(result)
