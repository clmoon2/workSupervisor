"""Tests for the adaptive recommendation engine."""
from __future__ import annotations

from keylog.analysis.recommendations import (
    Recommendation,
    generate_recommendations,
    get_practice_keys,
)
from keylog.storage.database import Database


class TestGenerateRecommendations:
    def test_empty_db(self, tmp_db: Database) -> None:
        recs = generate_recommendations(tmp_db)
        assert len(recs) == 1
        assert recs[0].category == "general"
        assert "Not enough data" in recs[0].title

    def test_with_data(self, populated_db: Database) -> None:
        """Small dataset may not trigger specific recs -- just verify no crash."""
        recs = generate_recommendations(populated_db)
        # Priorities should be sequential if any exist
        if recs:
            priorities = [r.priority for r in recs]
            assert priorities == sorted(priorities)

    def test_large_dataset_has_recs(self, large_db: Database) -> None:
        """Large dataset should always produce at least one recommendation."""
        recs = generate_recommendations(large_db)
        assert len(recs) > 0

    def test_large_dataset(self, large_db: Database) -> None:
        recs = generate_recommendations(large_db)
        assert len(recs) > 0
        # Should identify some weaknesses with 5000 keystrokes
        categories = {r.category for r in recs}
        # At least one non-general recommendation
        assert len(recs) > 1 or recs[0].category != "general"

    def test_max_recs_limit(self, large_db: Database) -> None:
        recs = generate_recommendations(large_db, max_recs=3)
        assert len(recs) <= 3

    def test_recommendation_structure(self, large_db: Database) -> None:
        recs = generate_recommendations(large_db)
        for r in recs:
            assert isinstance(r.priority, int)
            assert r.category in {"key", "bigram", "finger", "general"}
            assert len(r.title) > 0
            assert len(r.detail) > 0


class TestGetPracticeKeys:
    def test_empty_db(self, tmp_db: Database) -> None:
        keys = get_practice_keys(tmp_db)
        assert keys == []  # no data, no keys to practice

    def test_with_data(self, large_db: Database) -> None:
        keys = get_practice_keys(large_db, count=5)
        assert len(keys) <= 5
        # All should be single characters
        for k in keys:
            assert len(k) <= 2  # could be things like ';'

    def test_no_duplicates(self, large_db: Database) -> None:
        keys = get_practice_keys(large_db, count=20)
        assert len(keys) == len(set(keys))
