"""Tests for keyboard heatmap rendering."""
from __future__ import annotations

from rich.text import Text

from keylog.analysis.metrics import KeyMetrics
from keylog.display.heatmap import render_heatmap, render_mini_heatmap


def _make_metrics(keys_with_latency: dict[str, float]) -> list[KeyMetrics]:
    return [
        KeyMetrics(
            key=k, count=100,
            avg_latency_ms=lat, median_latency_ms=lat,
            p95_latency_ms=lat * 1.5, std_dev_ms=lat * 0.2,
            error_rate=0.02,
        )
        for k, lat in keys_with_latency.items()
    ]


class TestRenderHeatmap:
    def test_empty_metrics(self) -> None:
        result = render_heatmap([])
        assert isinstance(result, Text)
        assert len(result.plain) > 0

    def test_speed_mode(self) -> None:
        metrics = _make_metrics({"a": 100.0, "s": 150.0, "d": 200.0})
        result = render_heatmap(metrics, mode="speed")
        assert isinstance(result, Text)
        assert "a" in result.plain
        assert "speed" in result.plain

    def test_accuracy_mode(self) -> None:
        metrics = _make_metrics({"a": 100.0})
        result = render_heatmap(metrics, mode="accuracy")
        assert "accuracy" in result.plain

    def test_all_keys_rendered(self) -> None:
        all_keys = list("qwertyuiopasdfghjklzxcvbnm")
        metrics = _make_metrics({k: 100.0 + i * 10 for i, k in enumerate(all_keys)})
        result = render_heatmap(metrics)
        for k in all_keys:
            assert k in result.plain

    def test_contains_legend(self) -> None:
        metrics = _make_metrics({"a": 100.0, "z": 300.0})
        result = render_heatmap(metrics)
        assert "slow" in result.plain
        assert "fast" in result.plain


class TestRenderMiniHeatmap:
    def test_empty_metrics(self) -> None:
        result = render_mini_heatmap([])
        assert result == "No data"

    def test_basic_output(self) -> None:
        metrics = _make_metrics({"a": 100.0, "b": 200.0, "c": 300.0})
        result = render_mini_heatmap(metrics)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_length(self) -> None:
        all_keys = {chr(c): float(100 + c) for c in range(ord("a"), ord("z") + 1)}
        metrics = _make_metrics(all_keys)
        result = render_mini_heatmap(metrics)
        assert len(result) == 26  # one char per letter
