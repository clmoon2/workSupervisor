"""Tests for adaptive practice text generation."""
from __future__ import annotations

from keylog.practice.generator import (
    WORD_LIST,
    generate_drill_text,
    generate_practice_text,
)


class TestGeneratePracticeText:
    def test_general_practice(self) -> None:
        text = generate_practice_text(word_count=20, seed=42)
        words = text.split()
        assert len(words) == 20

    def test_targeted_practice(self) -> None:
        text = generate_practice_text(
            weak_keys=["z", "x", "q"],
            word_count=30,
            seed=42,
        )
        words = text.split()
        assert len(words) == 30
        # Targeted text should have more z/x/q than random
        text_lower = text.lower()
        target_count = sum(1 for c in text_lower if c in "zxq")
        assert target_count > 0

    def test_with_bigrams(self) -> None:
        text = generate_practice_text(
            weak_keys=["z"],
            weak_bigrams=[("t", "h"), ("q", "u")],
            word_count=30,
            seed=42,
        )
        assert len(text.split()) == 30

    def test_deterministic_with_seed(self) -> None:
        t1 = generate_practice_text(word_count=20, seed=99)
        t2 = generate_practice_text(word_count=20, seed=99)
        assert t1 == t2

    def test_different_seeds_differ(self) -> None:
        t1 = generate_practice_text(word_count=20, seed=1)
        t2 = generate_practice_text(word_count=20, seed=2)
        assert t1 != t2

    def test_no_empty_words(self) -> None:
        text = generate_practice_text(word_count=50, seed=42)
        for word in text.split():
            assert len(word) > 0

    def test_word_list_not_empty(self) -> None:
        assert len(WORD_LIST) > 100


class TestGenerateDrillText:
    def test_basic_drill(self) -> None:
        text = generate_drill_text(["z", "x"], length=10, seed=42)
        words = text.split()
        assert len(words) == 10

    def test_targets_weak_keys(self) -> None:
        text = generate_drill_text(["z"], length=20, seed=42)
        # 'z' should appear frequently in drill text
        z_count = text.count("z")
        assert z_count > 5

    def test_pronounceable(self) -> None:
        text = generate_drill_text(["t", "n", "s"], length=10, seed=42)
        for word in text.split():
            # Every word should have at least one vowel
            assert any(c in "aeiou" for c in word), f"'{word}' has no vowels"

    def test_word_length_range(self) -> None:
        text = generate_drill_text(["p", "l"], length=30, seed=42)
        for word in text.split():
            assert 3 <= len(word) <= 7

    def test_deterministic(self) -> None:
        t1 = generate_drill_text(["q"], length=10, seed=55)
        t2 = generate_drill_text(["q"], length=10, seed=55)
        assert t1 == t2
