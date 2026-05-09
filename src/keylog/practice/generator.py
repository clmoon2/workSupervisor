"""Adaptive practice text generation targeting weak keys and bigrams."""
from __future__ import annotations

import random

# Top ~800 common English words -- enough to build natural practice text
WORD_LIST = [
    "the", "be", "to", "of", "and", "a", "in", "that", "have", "i",
    "it", "for", "not", "on", "with", "he", "as", "you", "do", "at",
    "this", "but", "his", "by", "from", "they", "we", "say", "her", "she",
    "or", "an", "will", "my", "one", "all", "would", "there", "their", "what",
    "so", "up", "out", "if", "about", "who", "get", "which", "go", "me",
    "when", "make", "can", "like", "time", "no", "just", "him", "know", "take",
    "people", "into", "year", "your", "good", "some", "could", "them", "see",
    "other", "than", "then", "now", "look", "only", "come", "its", "over",
    "think", "also", "back", "after", "use", "two", "how", "our", "work",
    "first", "well", "way", "even", "new", "want", "because", "any", "these",
    "give", "day", "most", "us", "great", "between", "need", "large", "under",
    "never", "each", "much", "begin", "those", "both", "life", "being", "many",
    "family", "own", "still", "high", "last", "long", "story", "small", "another",
    "found", "live", "where", "around", "every", "world", "next", "below",
    "keep", "point", "system", "set", "place", "while", "help", "hand", "enough",
    "home", "right", "old", "number", "school", "through", "very", "night",
    "part", "change", "move", "left", "house", "group", "state", "turn", "start",
    "might", "run", "against", "always", "press", "close", "power", "open",
    "question", "possible", "head", "learn", "develop", "study", "book", "young",
    "important", "until", "form", "word", "program", "move", "problem", "however",
    "follow", "play", "interest", "present", "building", "company", "water",
    "room", "different", "write", "try", "provide", "service", "plan", "eye",
    "together", "city", "business", "side", "member", "hold", "game", "often",
    "real", "seem", "mind", "human", "end", "war", "within", "line", "second",
    "name", "example", "among", "bring", "short", "best", "sure", "during",
    "tell", "boy", "body", "face", "since", "area", "market", "thing", "stand",
    "already", "money", "fact", "child", "result", "level", "effect", "field",
    "kind", "cut", "produce", "away", "return", "able", "student", "job",
    "issue", "order", "control", "ground", "social", "light", "history",
    "simple", "special", "major", "free", "strong", "political", "reason",
    "early", "center", "force", "idea", "along", "action", "national",
    "period", "course", "local", "hard", "offer", "thought", "today",
    "person", "common", "full", "car", "low", "quality", "quite", "pay",
    "river", "continue", "six", "meet", "figure", "type", "value", "base",
    "several", "size", "report", "role", "model", "fund", "land", "age",
    "catch", "bit", "modern", "record", "table", "voice", "picture", "door",
    "public", "bad", "across", "ready", "reach", "event", "break", "drive",
    "accept", "black", "music", "spend", "appear", "tax", "happen", "film",
    "morning", "walk", "require", "single", "thousand", "practice", "month",
    "quarter", "material", "building", "project", "expect", "standard",
    "available", "quick", "view", "window", "paper", "above", "pull", "box",
    "explain", "mix", "fix", "join", "pick", "zero", "jump", "buzz",
    "quiz", "jinx", "pixel", "proxy", "relax", "complex", "oxygen",
    "zigzag", "jacket", "freeze", "squeeze", "plaque", "unique", "acquire",
    "anxiety", "magazine", "maximize", "organize", "recognize", "jockey",
    "kayak", "plaza", "gazette", "grizzly", "puzzle", "fizz", "fuzz",
    "jazz", "hazard", "wizard", "lizard", "blizzard", "drizzle",
    "frizzle", "guzzle", "muzzle", "nozzle", "exit", "extra", "exact",
    "exceed", "excite", "exclude", "excuse", "execute", "exempt", "exhaust",
    "exhibit", "expand", "expect", "expense", "explain", "explode", "export",
    "expose", "express", "extend", "extreme", "twelve", "twenty", "swift",
    "switch", "symbol", "syntax", "system", "thread", "phrase", "script",
    "knight", "wreck", "rhythm", "python", "flux", "crux", "apex",
]

VOWELS = set("aeiou")
CONSONANTS = set("bcdfghjklmnpqrstvwxyz")


def _score_word(word: str, weak_keys: set[str], weak_bigrams: set[tuple[str, str]]) -> float:
    """Score a word by how many weak keys/bigrams it exercises."""
    score = 0.0

    for ch in word:
        if ch in weak_keys:
            score += 2.0

    for i in range(len(word) - 1):
        pair = (word[i], word[i + 1])
        if pair in weak_bigrams:
            score += 3.0

    # Bonus for longer words (more practice per word)
    score += len(word) * 0.1

    return score


def generate_practice_text(
    weak_keys: list[str] | None = None,
    weak_bigrams: list[tuple[str, str]] | None = None,
    word_count: int = 50,
    seed: int | None = None,
) -> str:
    """Generate practice text weighted toward weak areas.

    If no weak keys/bigrams provided, generates balanced general practice.
    """
    if seed is not None:
        random.seed(seed)

    wk = set(weak_keys or [])
    wb = set(weak_bigrams or [])

    if not wk and not wb:
        # General practice -- sample uniformly
        words = random.choices(WORD_LIST, k=word_count)
        return " ".join(words)

    # Score every word
    scored = [(w, _score_word(w, wk, wb)) for w in WORD_LIST]

    # Split into targeted (score > 0) and filler
    targeted = [(w, s) for w, s in scored if s > 1.0]
    filler = [w for w, s in scored if s <= 1.0]

    if not targeted:
        return " ".join(random.choices(WORD_LIST, k=word_count))

    # 70% targeted, 30% filler for natural flow
    target_count = int(word_count * 0.7)
    filler_count = word_count - target_count

    weights = [s for _, s in targeted]
    target_words = random.choices(
        [w for w, _ in targeted],
        weights=weights,
        k=target_count,
    )
    filler_words = random.choices(filler, k=filler_count) if filler else []

    # Interleave for natural reading
    all_words = target_words + filler_words
    random.shuffle(all_words)

    return " ".join(all_words)


def generate_drill_text(
    target_keys: list[str],
    length: int = 30,
    seed: int | None = None,
) -> str:
    """Generate pseudo-words that heavily feature specific keys.

    Uses consonant-vowel patterns to create pronounceable nonsense
    (similar to keybr's approach).
    """
    if seed is not None:
        random.seed(seed)

    target_set = set(target_keys)
    target_vowels = [k for k in target_keys if k in VOWELS] or list("ae")
    target_consonants = [k for k in target_keys if k in CONSONANTS] or list("tn")

    words: list[str] = []
    for _ in range(length):
        wlen = random.randint(3, 7)
        word: list[str] = []
        use_consonant = random.random() > 0.3  # usually start with consonant

        for _ in range(wlen):
            if use_consonant:
                pool = target_consonants if random.random() < 0.7 else list(CONSONANTS)
            else:
                pool = target_vowels if random.random() < 0.6 else list(VOWELS)

            word.append(random.choice(pool))
            use_consonant = not use_consonant

        words.append("".join(word))

    return " ".join(words)
