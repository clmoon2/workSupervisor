"""Adaptive recommendation engine -- identifies what to practice next."""
from __future__ import annotations

from dataclasses import dataclass, field

from keylog.analysis.bigrams import BigramMetrics, compute_bigram_metrics
from keylog.analysis.errors import analyze_errors
from keylog.analysis.fingers import (
    FINGER_NAMES,
    Finger,
    FingerStats,
    compute_finger_stats,
    get_finger,
)
from keylog.analysis.metrics import KeyMetrics, compute_key_metrics
from keylog.storage.database import Database


@dataclass(slots=True)
class Recommendation:
    priority: int  # 1 = most urgent
    category: str  # "key", "bigram", "finger", "general"
    title: str
    detail: str
    practice_keys: list[str] = field(default_factory=list)


def generate_recommendations(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    max_recs: int = 8,
    typing_only: bool = False,
) -> list[Recommendation]:
    """Analyze typing data and produce prioritized improvement recommendations."""
    key_metrics = compute_key_metrics(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    bigram_metrics = compute_bigram_metrics(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)
    error_summary = analyze_errors(db, session_id=session_id, since_ms=since_ms, typing_only=typing_only)

    if not key_metrics:
        return [Recommendation(
            priority=1,
            category="general",
            title="Not enough data yet",
            detail="Keep typing! Need at least a few hundred keystrokes for meaningful analysis.",
        )]

    recs: list[Recommendation] = []
    priority = 1

    # -- Weakest keys ---------------------------------------------------------
    worst_keys = key_metrics[:5]  # already sorted worst-first
    if worst_keys:
        avg_score = sum(m.overall_score for m in key_metrics) / len(key_metrics)
        truly_weak = [m for m in worst_keys if m.overall_score < avg_score * 0.7]

        if truly_weak:
            keys_str = ", ".join(f"'{m.key}'" for m in truly_weak)
            speeds_str = ", ".join(f"{m.key}={m.median_latency_ms:.0f}ms" for m in truly_weak)
            recs.append(Recommendation(
                priority=priority,
                category="key",
                title=f"Weak keys: {keys_str}",
                detail=f"These keys are significantly slower than your average. "
                       f"Speeds: {speeds_str}. Focus on finger placement and "
                       f"muscle memory for these positions.",
                practice_keys=[m.key for m in truly_weak],
            ))
            priority += 1

    # -- Error-prone keys -----------------------------------------------------
    high_error_keys = [(k, r) for k, r in error_summary.worst_keys if r > 0.05][:5]
    if high_error_keys:
        keys_str = ", ".join(f"'{k}' ({r*100:.1f}%)" for k, r in high_error_keys)
        recs.append(Recommendation(
            priority=priority,
            category="key",
            title="High error-rate keys",
            detail=f"You frequently mistype these keys: {keys_str}. "
                   f"Slow down on these until accuracy improves.",
            practice_keys=[k for k, _ in high_error_keys],
        ))
        priority += 1

    # -- Slowest bigrams ------------------------------------------------------
    worst_bigrams = bigram_metrics[:10]
    if worst_bigrams:
        # Group by transition type
        same_finger_bg = [b for b in worst_bigrams if b.same_finger]
        same_hand_bg = [b for b in worst_bigrams if b.same_hand and not b.same_finger]

        if same_finger_bg:
            pairs_str = ", ".join(f"'{b.pair}' ({b.median_latency_ms:.0f}ms)" for b in same_finger_bg[:5])
            recs.append(Recommendation(
                priority=priority,
                category="bigram",
                title="Slow same-finger bigrams",
                detail=f"Same-finger transitions are your bottleneck: {pairs_str}. "
                       f"These require lifting and re-striking with the same finger.",
                practice_keys=list({b.key_from for b in same_finger_bg[:5]} |
                                   {b.key_to for b in same_finger_bg[:5]}),
            ))
            priority += 1

        if same_hand_bg:
            pairs_str = ", ".join(f"'{b.pair}' ({b.median_latency_ms:.0f}ms)" for b in same_hand_bg[:5])
            recs.append(Recommendation(
                priority=priority,
                category="bigram",
                title="Slow same-hand transitions",
                detail=f"These same-hand pairs are slowing you down: {pairs_str}.",
                practice_keys=list({b.key_from for b in same_hand_bg[:5]} |
                                   {b.key_to for b in same_hand_bg[:5]}),
            ))
            priority += 1

    # -- Finger analysis ------------------------------------------------------
    total_presses = sum(m.count for m in key_metrics)
    key_dicts = [m.to_dict() for m in key_metrics]
    finger_stats = compute_finger_stats(key_dicts, total_presses)

    if finger_stats:
        avg_finger_latency = sum(f.avg_latency_ms for f in finger_stats) / len(finger_stats)
        slow_fingers = [f for f in finger_stats
                        if f.avg_latency_ms > avg_finger_latency * 1.3
                        and f.finger != Finger.THUMB]

        if slow_fingers:
            names = ", ".join(f"{f.name} ({f.avg_latency_ms:.0f}ms)" for f in slow_fingers)
            recs.append(Recommendation(
                priority=priority,
                category="finger",
                title="Slow fingers",
                detail=f"These fingers are notably slower: {names}. "
                       f"Consider targeted finger exercises.",
            ))
            priority += 1

        # Check for imbalanced finger load
        high_error_fingers = [f for f in finger_stats
                              if f.error_rate > error_summary.backspace_rate * 1.5
                              and f.finger != Finger.THUMB]
        if high_error_fingers:
            names = ", ".join(f"{f.name} ({f.error_rate*100:.1f}%)" for f in high_error_fingers)
            recs.append(Recommendation(
                priority=priority,
                category="finger",
                title="Inaccurate fingers",
                detail=f"Error rates are high for: {names}. "
                       f"Your overall rate is {error_summary.backspace_rate*100:.1f}%.",
            ))
            priority += 1

    # -- General tips ---------------------------------------------------------
    if error_summary.backspace_rate > 0.08:
        recs.append(Recommendation(
            priority=priority,
            category="general",
            title="High overall error rate",
            detail=f"Your backspace rate is {error_summary.backspace_rate*100:.1f}%. "
                   f"Try slowing down by 10-15% to build accuracy -- speed follows accuracy.",
        ))
        priority += 1

    if error_summary.avg_burst_length > 3:
        recs.append(Recommendation(
            priority=priority,
            category="general",
            title="Long correction bursts",
            detail=f"Average correction burst is {error_summary.avg_burst_length:.1f} backspaces. "
                   f"You tend to delete whole words rather than single characters. "
                   f"Try catching errors earlier.",
        ))
        priority += 1

    return recs[:max_recs]


def get_practice_keys(
    db: Database,
    session_id: int | None = None,
    since_ms: float | None = None,
    count: int = 10,
) -> list[str]:
    """Return the top keys that need practice, for the text generator."""
    recs = generate_recommendations(db, session_id=session_id, since_ms=since_ms)
    keys: list[str] = []
    seen: set[str] = set()
    for rec in recs:
        for k in rec.practice_keys:
            if k not in seen:
                keys.append(k)
                seen.add(k)
            if len(keys) >= count:
                return keys
    return keys
