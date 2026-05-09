"""Real-time focus score computation."""
from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass

from keylog.analysis.metrics import MAX_GAP_MS, MIN_GAP_MS, SKIP_KEYS
from keylog.focus.config import FocusConfig
from keylog.storage.database import Database


@dataclass(slots=True)
class FocusSnapshot:
    timestamp: float
    score: int  # 0-100 composite
    switch_rate: float  # switches per minute
    switch_score: int
    productive_ratio: float  # 0.0-1.0
    productivity_score: int
    typing_cv: float  # coefficient of variation
    consistency_score: int
    focus_block_minutes: float
    block_score: int
    current_app: str
    current_title: str
    is_distracting: bool
    keystrokes_last_min: int


class FocusScorer:
    """Computes a 0-100 focus score from recent DB data."""

    # Scoring window: how far back to look for each component
    SWITCH_WINDOW_SEC = 300    # 5 min for context switch rate
    RHYTHM_WINDOW_SEC = 120    # 2 min for typing consistency
    PROD_WINDOW_SEC = 300      # 5 min for productive ratio

    # Weights for composite score
    W_SWITCH = 0.30
    W_PRODUCTIVE = 0.30
    W_BLOCK = 0.25
    W_CONSISTENCY = 0.15

    def __init__(self, db: Database, config: FocusConfig) -> None:
        self.db = db
        self.config = config

    def compute(self) -> FocusSnapshot:
        now_ms = time.time() * 1000

        # 1. Context switch rate
        switch_rate, switch_score = self._score_switches(now_ms)

        # 2. Productive vs distracting time
        prod_ratio, prod_score, current_app, current_title, is_distracting = (
            self._score_productivity(now_ms)
        )

        # 3. Typing rhythm consistency
        typing_cv, consist_score, keystrokes_last_min = self._score_consistency(now_ms)

        # 4. Current focus block length
        block_min, block_score = self._score_block_length(now_ms)

        # Composite
        composite = (
            self.W_SWITCH * switch_score
            + self.W_PRODUCTIVE * prod_score
            + self.W_BLOCK * block_score
            + self.W_CONSISTENCY * consist_score
        )
        score = max(0, min(100, int(round(composite))))

        return FocusSnapshot(
            timestamp=time.time(),
            score=score,
            switch_rate=switch_rate,
            switch_score=switch_score,
            productive_ratio=prod_ratio,
            productivity_score=prod_score,
            typing_cv=typing_cv,
            consistency_score=consist_score,
            focus_block_minutes=block_min,
            block_score=block_score,
            current_app=current_app,
            current_title=current_title,
            is_distracting=is_distracting,
            keystrokes_last_min=keystrokes_last_min,
        )

    def _score_switches(self, now_ms: float) -> tuple[float, int]:
        """Score context switch rate. Fewer switches = higher score."""
        since_ms = now_ms - self.SWITCH_WINDOW_SEC * 1000
        windows = self.db.get_window_activity(since_ms=since_ms)

        if len(windows) < 2:
            return 0.0, 100

        # Count context switches, but ignore switches between productive apps.
        # Terminal <-> Claude tab <-> GitHub is workflow, not scatterbrain.
        switches = 0
        for i in range(1, len(windows)):
            prev_proc = (windows[i - 1].get("process_name") or "").lower()
            curr_proc = (windows[i].get("process_name") or "").lower()
            if prev_proc == curr_proc:
                continue
            prev_title = (windows[i - 1].get("window_title") or "").lower()
            curr_title = (windows[i].get("window_title") or "").lower()
            # Both productive? Not a real context switch.
            if (self._is_productive(prev_proc) or self._has_productive_title(prev_title)) and \
               (self._is_productive(curr_proc) or self._has_productive_title(curr_title)):
                continue
            switches += 1

        window_minutes = self.SWITCH_WINDOW_SEC / 60.0
        rate = switches / window_minutes

        # Sigmoid mapping: 0 switches/min = 100, 3+/min = ~0
        # score = 100 / (1 + e^(2*(rate - 1.5)))
        score = 100 / (1 + math.exp(2 * (rate - 1.5)))
        return rate, max(0, min(100, int(round(score))))

    def _score_productivity(
        self, now_ms: float
    ) -> tuple[float, int, str, str, bool]:
        """Score time in productive vs distracting apps."""
        since_ms = now_ms - self.PROD_WINDOW_SEC * 1000
        windows = self.db.get_window_activity(since_ms=since_ms)

        current_app = ""
        current_title = ""
        is_distracting = False

        if not windows:
            return 1.0, 100, current_app, current_title, is_distracting

        # Get the most recent window as "current"
        latest = windows[-1]
        current_app = (latest.get("process_name") or "").lower()
        current_title = latest.get("window_title") or ""
        is_distracting = self._is_distracting(current_app, current_title)

        productive_ms = 0.0
        distracting_ms = 0.0
        neutral_ms = 0.0

        for w in windows:
            proc = (w.get("process_name") or "").lower()
            title = (w.get("window_title") or "").lower()
            ended = w.get("ended_ms")
            if ended is None:
                ended = now_ms
            started = max(w["started_ms"], since_ms)
            duration = max(0, ended - started)

            if self._is_productive(proc) or self._has_productive_title(title):
                productive_ms += duration
            elif self._is_distracting(proc, title):
                distracting_ms += duration
            else:
                neutral_ms += duration

        total = productive_ms + distracting_ms + neutral_ms
        if total == 0:
            return 1.0, 100, current_app, current_title, is_distracting

        # Productive ratio: productive / (productive + distracting)
        # Neutral time doesn't penalize
        relevant = productive_ms + distracting_ms
        if relevant == 0:
            ratio = 1.0
        else:
            ratio = productive_ms / relevant

        score = int(round(ratio * 100))
        return ratio, score, current_app, current_title, is_distracting

    def _score_consistency(self, now_ms: float) -> tuple[float, int, int]:
        """Score typing rhythm consistency. Lower CV = higher score."""
        since_ms = now_ms - self.RHYTHM_WINDOW_SEC * 1000
        events = self.db.get_press_events(since_ms=since_ms)

        # Count keystrokes in last 60s for activity indicator
        one_min_ago = now_ms - 60_000
        keystrokes_last_min = sum(
            1 for e in events
            if e["timestamp_ms"] >= one_min_ago and e["key"] not in SKIP_KEYS
        )

        # Need enough events for meaningful rhythm analysis
        if len(events) < 10:
            return 0.0, 50, keystrokes_last_min

        intervals: list[float] = []
        prev = None
        for ev in events:
            if ev["key"] in SKIP_KEYS:
                prev = ev
                continue
            if prev is not None and prev["key"] not in SKIP_KEYS:
                gap = ev["timestamp_ms"] - prev["timestamp_ms"]
                if MIN_GAP_MS < gap < MAX_GAP_MS:
                    intervals.append(gap)
            prev = ev

        if len(intervals) < 5:
            return 0.0, 50, keystrokes_last_min

        mean = statistics.mean(intervals)
        if mean == 0:
            return 0.0, 50, keystrokes_last_min

        stdev = statistics.stdev(intervals)
        cv = stdev / mean

        # Map CV to score: CV <= 0.3 = 100, CV >= 1.5 = 0
        if cv <= 0.3:
            score = 100
        elif cv >= 1.5:
            score = 0
        else:
            score = int(round(100 * (1 - (cv - 0.3) / 1.2)))

        return cv, max(0, min(100, score)), keystrokes_last_min

    def _score_block_length(self, now_ms: float) -> tuple[float, int]:
        """Score how long the current focus block has been uninterrupted."""
        # Look back up to 60 minutes
        since_ms = now_ms - 3_600_000
        windows = self.db.get_window_activity(since_ms=since_ms)

        if not windows:
            return 0.0, 0

        # Walk backwards to find the last "significant" context switch
        # A significant switch is moving to/from a distracting app
        block_start = windows[-1]["started_ms"]

        for i in range(len(windows) - 1, 0, -1):
            curr_proc = (windows[i].get("process_name") or "").lower()
            prev_proc = (windows[i - 1].get("process_name") or "").lower()
            curr_title = (windows[i].get("window_title") or "").lower()
            prev_title = (windows[i - 1].get("window_title") or "").lower()

            # A significant switch: different process AND one of them is distracting
            if curr_proc != prev_proc:
                either_distracting = (
                    self._is_distracting(curr_proc, curr_title)
                    or self._is_distracting(prev_proc, prev_title)
                )
                if either_distracting:
                    block_start = windows[i]["started_ms"]
                    break
                # Even productive-to-productive switches break the block if
                # there are too many rapid switches
        else:
            block_start = windows[0]["started_ms"]

        block_minutes = (now_ms - block_start) / 60_000

        # Map minutes to score: 0 min = 0, 25+ min = 100
        if block_minutes >= 25:
            score = 100
        else:
            score = int(round(block_minutes / 25.0 * 100))

        return block_minutes, max(0, min(100, score))

    def _is_distracting(self, process_name: str, title: str = "") -> bool:
        proc = process_name.lower()
        title_lower = title.lower()
        for app in self.config.distracting_apps:
            if app.lower() in proc:
                return True
        for pattern in self.config.distracting_titles:
            if pattern.lower() in title_lower:
                return True
        return False

    def _is_productive(self, process_name: str) -> bool:
        proc = process_name.lower()
        for app in self.config.productive_apps:
            if app.lower() in proc:
                return True
        return False

    def _has_productive_title(self, title: str) -> bool:
        """Check if a window title matches a productive pattern (e.g. Claude, GitHub docs)."""
        title_lower = title.lower()
        for pattern in self.config.productive_titles:
            if pattern.lower() in title_lower:
                return True
        return False
