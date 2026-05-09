#!/usr/bin/env python3
"""Comprehensive typing speed and quality analysis from keylogger database."""

import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = "/tmp/keylog_frozen.db"
OUTPUT = Path("/home/carlunpen/keylogger/data/typing_analysis_report.md")

GAME_PROCESSES = {
    "steam", "steamwebhelper", "steam.exe", "steamwebhelper.exe",
    "epicgameslauncher", "epicgameslauncher.exe",
    "riot client.exe", "bakkesmod.exe",
    "cs2.exe", "csgo.exe", "cstrike_win64.exe", "hl.exe",
    "valorant-win64-shipping.exe", "rocketleague.exe", "forhonor.exe",
    "fpsaimtrainer-win64-shipping.exe",
    "osu!.exe", "mcengine_dx11.exe", "mcengine.exe",
    "geometrydash.exe", "thronefall.exe", "trombonechamp.exe",
    "playne-win64-shipping.exe",
    "i am your beast.exe", "legostarwarssaga.exe", "legoclonewars.exe",
    "robloxplayerbeta.exe", "fallout3launcher.exe",
    "mc-webview-cnt.exe",
    "turing complete.exe",
}
IDLE_PROCESSES = {
    "lockapp.exe", "applicationframehost.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "splashscreen.exe", "openwith.exe",
    "ui32.exe", "glorious core.exe", "update.exe", "phoneexperiencehost.exe",
}
IDLE_TITLE_SUBSTRINGS = ["new tab"]
IDLE_MIN_DURATION_MS = 5 * 60 * 1000

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()


def is_game(process_name: str) -> bool:
    return (process_name or "").lower() in GAME_PROCESSES


def is_idle_process(process_name: str) -> bool:
    return (process_name or "").lower() in IDLE_PROCESSES


def is_idle_window(title: str, started_ms: float, ended_ms: float) -> bool:
    if not title or ended_ms is None or started_ms is None:
        return False
    if (ended_ms - started_ms) < IDLE_MIN_DURATION_MS:
        return False
    t = title.lower()
    return any(sub in t for sub in IDLE_TITLE_SUBSTRINGS)


cur.execute("SELECT process_name, window_title, started_ms, ended_ms FROM window_activity WHERE ended_ms IS NOT NULL")
EXCLUDE_RANGES: list[tuple[float, float]] = []
for r in cur.fetchall():
    if (is_game(r["process_name"])
            or is_idle_process(r["process_name"])
            or is_idle_window(r["window_title"], r["started_ms"], r["ended_ms"])):
        EXCLUDE_RANGES.append((r["started_ms"], r["ended_ms"]))
EXCLUDE_RANGES.sort()
_EXCLUDE_STARTS = [s for s, _ in EXCLUDE_RANGES]


def in_excluded(ts: float) -> bool:
    import bisect
    idx = bisect.bisect_right(_EXCLUDE_STARTS, ts) - 1
    if idx < 0:
        return False
    s, e = EXCLUDE_RANGES[idx]
    return s <= ts <= e

report_lines: list[str] = []

def w(line: str = ""):
    report_lines.append(line)

def table_header(cols: list[str]):
    w("| " + " | ".join(cols) + " |")
    w("| " + " | ".join(["---"] * len(cols)) + " |")

def table_row(vals: list):
    w("| " + " | ".join(str(v) for v in vals) + " |")

# ============================================================
# Load all press events
# ============================================================
cur.execute("""
    SELECT id, session_id, key, key_code, timestamp_ms
    FROM keystrokes
    WHERE event_type = 'press'
    ORDER BY timestamp_ms
""")
raw_all_presses = cur.fetchall()
raw_press_count = len(raw_all_presses)
all_presses = [p for p in raw_all_presses if not in_excluded(p["timestamp_ms"])]
press_count = len(all_presses)
excluded_press_count = raw_press_count - press_count

# Per-session presses
session_presses: dict[int, list] = defaultdict(list)
for p in all_presses:
    session_presses[p["session_id"]].append(p)

# ============================================================
# SECTION 1: Sessions overview
# ============================================================
w("# Typing Speed and Quality Analysis Report")
w()
w(f"*Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}*")
w()
w("---")
w()
w("## 1. Sessions Overview")
w()
w(f"*Filtered out: {len(EXCLUDE_RANGES)} window segments (games + idle 'New Tab' windows >5min). "
  f"Excluded {excluded_press_count} keypresses ({excluded_press_count/raw_press_count*100:.1f}% of raw).*")
w()

cur.execute("SELECT * FROM sessions ORDER BY id")
sessions = cur.fetchall()

table_header(["Session", "Start Time", "Duration (min)", "Press Events", "Total Events (press+release)"])
for s in sessions:
    sid = s["id"]
    sp = session_presses[sid]
    if not sp:
        continue
    dur_min = (sp[-1]["timestamp_ms"] - sp[0]["timestamp_ms"]) / 1000 / 60
    cur.execute("SELECT COUNT(*) as c FROM keystrokes WHERE session_id=?", (sid,))
    total_events = cur.fetchone()["c"]
    table_row([
        sid,
        s["start_time"][:19].replace("T", " "),
        f"{dur_min:.1f}",
        len(sp),
        total_events,
    ])

w()

# ============================================================
# Helper: character keys (not modifiers/special)
# ============================================================
MODIFIER_KEYS = {
    "shift", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r", "cmd",
    "caps_lock", "esc", "tab", "f1", "f2", "f3", "f4", "f5", "f6",
    "f7", "f8", "f9", "f10", "f11", "f12",
    "up", "down", "left", "right",
    "media_volume_up", "media_volume_down", "media_play_pause",
}

def is_char_key(key: str) -> bool:
    """Return True if key produces a character (letter, number, symbol, space, enter, backspace)."""
    if key in MODIFIER_KEYS:
        return False
    if key.startswith("<") and key.endswith(">"):
        return False
    # Control chars
    if len(key) == 1 and ord(key) < 32:
        return False
    return True

char_presses = [p for p in all_presses if is_char_key(p["key"])]
char_count = len(char_presses)

# ============================================================
# SECTION 2: Overall typing speed (WPM)
# ============================================================
w("## 2. Overall Typing Speed (WPM)")
w()

PAUSE_THRESHOLD_MS = 5000  # 5 seconds

def compute_wpm_segments(presses: list, pause_ms: float = PAUSE_THRESHOLD_MS) -> list[tuple]:
    """Return typing segments as (char_count, duration_ms) after splitting on pauses."""
    if len(presses) < 2:
        return []
    segments = []
    seg_start = 0
    for i in range(1, len(presses)):
        gap = presses[i]["timestamp_ms"] - presses[i - 1]["timestamp_ms"]
        if gap > pause_ms:
            seg_chars = i - seg_start
            seg_dur = presses[i - 1]["timestamp_ms"] - presses[seg_start]["timestamp_ms"]
            if seg_dur > 0 and seg_chars > 1:
                segments.append((seg_chars, seg_dur))
            seg_start = i
    # last segment
    seg_chars = len(presses) - seg_start
    seg_dur = presses[-1]["timestamp_ms"] - presses[seg_start]["timestamp_ms"]
    if seg_dur > 0 and seg_chars > 1:
        segments.append((seg_chars, seg_dur))
    return segments

segments = compute_wpm_segments(char_presses)
total_chars_typed = sum(s[0] for s in segments)
total_typing_ms = sum(s[1] for s in segments)
total_typing_min = total_typing_ms / 1000 / 60

overall_wpm = (total_chars_typed / 5) / total_typing_min if total_typing_min > 0 else 0

# Rolling 60-second window WPM for peak
def rolling_wpm(presses: list, window_ms: float = 60000) -> list[float]:
    wpms = []
    if len(presses) < 2:
        return wpms
    left = 0
    for right in range(1, len(presses)):
        while presses[right]["timestamp_ms"] - presses[left]["timestamp_ms"] > window_ms:
            left += 1
        if left < right:
            chars_in_window = right - left + 1
            dur = presses[right]["timestamp_ms"] - presses[left]["timestamp_ms"]
            if dur > 5000:  # at least 5s of typing in window
                wpm = (chars_in_window / 5) / (dur / 1000 / 60)
                wpms.append(wpm)
    return wpms

rolling = rolling_wpm(char_presses)
peak_wpm = max(rolling) if rolling else 0
median_wpm = statistics.median(rolling) if rolling else 0

# Per-segment WPMs for distribution
seg_wpms = []
for sc, sd in segments:
    if sd > 2000:  # at least 2s segment
        seg_wpms.append((sc / 5) / (sd / 1000 / 60))

w(f"- **Total character keypresses**: {char_count}")
w(f"- **Active typing time** (excluding pauses >5s): {total_typing_min:.1f} minutes")
w(f"- **Average WPM**: {overall_wpm:.1f}")
w(f"- **Peak WPM** (best 60-second window): {peak_wpm:.1f}")
w(f"- **Median WPM** (across 60-second windows): {median_wpm:.1f}")
if seg_wpms:
    w(f"- **Segment WPM range**: {min(seg_wpms):.1f} -- {max(seg_wpms):.1f}")
w()

# ============================================================
# SECTION 3: Key-to-key latency analysis
# ============================================================
w("## 3. Key-to-Key Latency Analysis")
w()

# Compute inter-key intervals for char presses, filtering pauses
latencies: list[float] = []
latency_pairs: list[tuple[str, str, float]] = []

for i in range(1, len(char_presses)):
    gap = char_presses[i]["timestamp_ms"] - char_presses[i - 1]["timestamp_ms"]
    if 0 < gap < PAUSE_THRESHOLD_MS:
        latencies.append(gap)
        latency_pairs.append((char_presses[i - 1]["key"], char_presses[i]["key"], gap))

latencies_sorted = sorted(latencies)
n = len(latencies_sorted)

def percentile(data: list[float], p: float) -> float:
    idx = int(p / 100 * (len(data) - 1))
    return data[idx]

avg_lat = statistics.mean(latencies)
med_lat = statistics.median(latencies)
p5 = percentile(latencies_sorted, 5)
p25 = percentile(latencies_sorted, 25)
p75 = percentile(latencies_sorted, 75)
p95 = percentile(latencies_sorted, 95)

w(f"- **Total inter-key intervals analyzed**: {n}")
w(f"- **Average latency**: {avg_lat:.1f} ms")
w(f"- **Median latency**: {med_lat:.1f} ms")
w(f"- **P5**: {p5:.1f} ms | **P25**: {p25:.1f} ms | **P75**: {p75:.1f} ms | **P95**: {p95:.1f} ms")
w()

# Distribution buckets
buckets = [
    ("<50ms", lambda x: x < 50),
    ("50-100ms", lambda x: 50 <= x < 100),
    ("100-200ms", lambda x: 100 <= x < 200),
    ("200-500ms", lambda x: 200 <= x < 500),
    ("500ms+", lambda x: x >= 500),
]

w("### Latency Distribution")
w()
table_header(["Bucket", "Count", "Percentage"])
for label, fn in buckets:
    cnt = sum(1 for l in latencies if fn(l))
    table_row([label, cnt, f"{cnt/n*100:.1f}%"])
w()

# Fastest and slowest key transitions (min 5 occurrences)
transition_stats: dict[tuple[str, str], list[float]] = defaultdict(list)
for k1, k2, gap in latency_pairs:
    transition_stats[(k1, k2)].append(gap)

qualified = {k: v for k, v in transition_stats.items() if len(v) >= 5}

w("### 10 Fastest Key Transitions (min 5 occurrences)")
w()
table_header(["From", "To", "Avg (ms)", "Median (ms)", "Count"])
fastest = sorted(qualified.items(), key=lambda x: statistics.median(x[1]))[:10]
for (k1, k2), vals in fastest:
    table_row([k1, k2, f"{statistics.mean(vals):.1f}", f"{statistics.median(vals):.1f}", len(vals)])
w()

w("### 10 Slowest Key Transitions (min 5 occurrences)")
w()
table_header(["From", "To", "Avg (ms)", "Median (ms)", "Count"])
slowest = sorted(qualified.items(), key=lambda x: statistics.median(x[1]), reverse=True)[:10]
for (k1, k2), vals in slowest:
    table_row([k1, k2, f"{statistics.mean(vals):.1f}", f"{statistics.median(vals):.1f}", len(vals)])
w()

# ============================================================
# SECTION 4: Bigram analysis
# ============================================================
w("## 4. Bigram Analysis")
w()

# Bigrams from char presses (only letter/number/common)
bigram_stats: dict[str, list[float]] = defaultdict(list)
for k1, k2, gap in latency_pairs:
    if gap < PAUSE_THRESHOLD_MS:
        bigram = f"{k1}{k2}"
        bigram_stats[bigram].append(gap)

# Top 30 most common
w("### Top 30 Most Common Bigrams")
w()
table_header(["Bigram", "Count", "Avg Latency (ms)", "Median Latency (ms)"])
common_bigrams = sorted(bigram_stats.items(), key=lambda x: len(x[1]), reverse=True)[:30]
for bg, vals in common_bigrams:
    table_row([f"`{bg}`", len(vals), f"{statistics.mean(vals):.1f}", f"{statistics.median(vals):.1f}"])
w()

# Fastest/slowest bigrams (min 5 occ)
qualified_bg = {k: v for k, v in bigram_stats.items() if len(v) >= 5}

w("### 15 Fastest Bigrams (min 5 occurrences)")
w()
table_header(["Bigram", "Count", "Avg Latency (ms)", "Median Latency (ms)"])
fastest_bg = sorted(qualified_bg.items(), key=lambda x: statistics.median(x[1]))[:15]
for bg, vals in fastest_bg:
    table_row([f"`{bg}`", len(vals), f"{statistics.mean(vals):.1f}", f"{statistics.median(vals):.1f}"])
w()

w("### 15 Slowest Bigrams (min 5 occurrences)")
w()
table_header(["Bigram", "Count", "Avg Latency (ms)", "Median Latency (ms)"])
slowest_bg = sorted(qualified_bg.items(), key=lambda x: statistics.median(x[1]), reverse=True)[:15]
for bg, vals in slowest_bg:
    table_row([f"`{bg}`", len(vals), f"{statistics.mean(vals):.1f}", f"{statistics.median(vals):.1f}"])
w()

# Same-finger bigrams
FINGER_MAP = {
    # Left pinky
    "q": "L-pinky", "a": "L-pinky", "z": "L-pinky", "1": "L-pinky", "!": "L-pinky",
    # Left ring
    "w": "L-ring", "s": "L-ring", "x": "L-ring", "2": "L-ring", "@": "L-ring",
    # Left middle
    "e": "L-middle", "d": "L-middle", "c": "L-middle", "3": "L-middle",
    # Left index
    "r": "L-index", "f": "L-index", "v": "L-index", "4": "L-index",
    "t": "L-index", "g": "L-index", "b": "L-index", "5": "L-index",
    # Right index
    "y": "R-index", "h": "R-index", "n": "R-index", "6": "R-index",
    "u": "R-index", "j": "R-index", "m": "R-index", "7": "R-index",
    # Right middle
    "i": "R-middle", "k": "R-middle", ",": "R-middle", "8": "R-middle",
    # Right ring
    "o": "R-ring", "l": "R-ring", ".": "R-ring", "9": "R-ring",
    # Right pinky
    "p": "R-pinky", ";": "R-pinky", ":": "R-pinky", "/": "R-pinky", "0": "R-pinky",
    "'": "R-pinky", "?": "R-pinky", "-": "R-pinky", "=": "R-pinky", "+": "R-pinky",
    "backspace": "R-pinky", "enter": "R-pinky",
    # Thumbs
    "space": "Thumbs",
}

w("### Same-Finger Bigrams (potential bottlenecks, min 5 occurrences)")
w()
table_header(["Bigram", "Finger", "Count", "Median Latency (ms)"])
same_finger_rows = []
for bg, vals in qualified_bg.items():
    if len(bg) >= 2:
        # Try to identify keys -- bigrams are concatenated so we need to use the pair data
        pass

# Redo using transition_stats which has proper key pairs
same_finger_bgs = []
for (k1, k2), vals in qualified.items():
    f1 = FINGER_MAP.get(k1)
    f2 = FINGER_MAP.get(k2)
    if f1 and f2 and f1 == f2 and k1 != k2:
        same_finger_bgs.append((k1, k2, f1, len(vals), statistics.median(vals)))

same_finger_bgs.sort(key=lambda x: -x[3])  # by count
for k1, k2, finger, cnt, med in same_finger_bgs[:20]:
    table_row([f"`{k1}{k2}`", finger, cnt, f"{med:.1f}"])
w()

# ============================================================
# SECTION 5: Error analysis
# ============================================================
w("## 5. Error Analysis")
w()

backspace_presses = [p for p in all_presses if p["key"] == "backspace"]
bs_count = len(backspace_presses)
error_rate = bs_count / press_count * 100

w(f"- **Total backspaces**: {bs_count}")
w(f"- **Total keypresses**: {press_count}")
w(f"- **Error rate**: {error_rate:.2f}% ({bs_count}/{press_count})")
w()

# Keys most often preceding backspace
pre_backspace: Counter = Counter()
for i in range(1, len(all_presses)):
    if all_presses[i]["key"] == "backspace":
        pre_backspace[all_presses[i - 1]["key"]] += 1

w("### Keys Most Often Preceding Backspace")
w()
table_header(["Key", "Count", "% of all backspaces"])
for key, cnt in pre_backspace.most_common(15):
    table_row([f"`{key}`", cnt, f"{cnt/bs_count*100:.1f}%"])
w()

# Correction bursts (consecutive backspaces within 500ms)
w("### Correction Bursts (consecutive backspaces within 500ms)")
w()
bursts: list[int] = []
current_burst = 1
for i in range(1, len(backspace_presses)):
    gap = backspace_presses[i]["timestamp_ms"] - backspace_presses[i - 1]["timestamp_ms"]
    if gap < 500:
        current_burst += 1
    else:
        if current_burst > 1:
            bursts.append(current_burst)
        current_burst = 1
if current_burst > 1:
    bursts.append(current_burst)

burst_counter = Counter(bursts)
w(f"- **Total correction bursts**: {len(bursts)}")
if bursts:
    w(f"- **Average burst length**: {statistics.mean(bursts):.1f} backspaces")
    w(f"- **Longest burst**: {max(bursts)} backspaces")
    w()
    w("**Burst length distribution:**")
    w()
    table_header(["Burst Length", "Occurrences"])
    for length in sorted(burst_counter.keys()):
        table_row([length, burst_counter[length]])
w()

# Effective WPM
wasted_chars = bs_count * 2  # each backspace = 1 wasted + 1 correction keystroke
effective_chars = total_chars_typed - wasted_chars
effective_wpm = (effective_chars / 5) / total_typing_min if total_typing_min > 0 else 0
w(f"- **Gross WPM**: {overall_wpm:.1f}")
w(f"- **Effective WPM** (accounting for corrections): {effective_wpm:.1f}")
w(f"- **WPM lost to corrections**: {overall_wpm - effective_wpm:.1f}")
w()

# ============================================================
# SECTION 6: Finger and hand balance
# ============================================================
w("## 6. Finger and Hand Balance")
w()

finger_counts: Counter = Counter()
for p in char_presses:
    finger = FINGER_MAP.get(p["key"], "Unknown")
    finger_counts[finger] += 1

w("### Load Per Finger")
w()
table_header(["Finger", "Keystrokes", "% of Total"])
for finger, cnt in finger_counts.most_common():
    table_row([finger, cnt, f"{cnt/char_count*100:.1f}%"])
w()

# Hand balance
left_keys = sum(cnt for f, cnt in finger_counts.items() if f.startswith("L-"))
right_keys = sum(cnt for f, cnt in finger_counts.items() if f.startswith("R-"))
thumb_keys = finger_counts.get("Thumbs", 0)
unknown_keys = finger_counts.get("Unknown", 0)

w("### Hand Balance (excluding thumbs and unmapped)")
w()
total_lr = left_keys + right_keys
if total_lr > 0:
    w(f"- **Left hand**: {left_keys} keystrokes ({left_keys/total_lr*100:.1f}%)")
    w(f"- **Right hand**: {right_keys} keystrokes ({right_keys/total_lr*100:.1f}%)")
    w(f"- **Thumbs (space)**: {thumb_keys}")
    w(f"- **Unmapped/special**: {unknown_keys}")
w()

# Identify overloaded fingers (>15% of total)
w("### Overloaded Fingers (>12% of mapped keystrokes)")
w()
overloaded = [(f, c) for f, c in finger_counts.items() if f not in ("Unknown", "Thumbs") and c / total_lr > 0.12]
if overloaded:
    for f, c in sorted(overloaded, key=lambda x: -x[1]):
        w(f"- **{f}**: {c/total_lr*100:.1f}% -- overloaded")
else:
    w("No fingers exceed the 12% threshold.")
w()

# ============================================================
# SECTION 7: Rhythm analysis
# ============================================================
w("## 7. Rhythm Analysis")
w()

std_lat = statistics.stdev(latencies)
w(f"- **Standard deviation of inter-key intervals**: {std_lat:.1f} ms")
w(f"- **Coefficient of variation**: {std_lat/avg_lat*100:.1f}%")
w()

# Stumble patterns (latency > 3x running average)
w("### Stumble Patterns (latency >3x running average)")
w()
WINDOW = 20  # running average window
stumbles: list[tuple[int, str, str, float, float]] = []
for i in range(WINDOW, len(latency_pairs)):
    recent_avg = statistics.mean([latency_pairs[j][2] for j in range(i - WINDOW, i)])
    current = latency_pairs[i][2]
    if current > 3 * recent_avg and current > 200:  # meaningful stumble
        stumbles.append((i, latency_pairs[i][0], latency_pairs[i][1], current, recent_avg))

w(f"- **Total stumble events**: {len(stumbles)}")
if stumbles:
    # Most common stumble transitions
    stumble_transitions = Counter((s[1], s[2]) for s in stumbles)
    w()
    w("**Most common stumble transitions:**")
    w()
    table_header(["From", "To", "Stumble Count"])
    for (k1, k2), cnt in stumble_transitions.most_common(15):
        table_row([f"`{k1}`", f"`{k2}`", cnt])
w()

# Fatigue analysis: does typing slow down within sessions?
w("### Fatigue Analysis (speed over time within sessions)")
w()

for sid, sp in sorted(session_presses.items()):
    char_sp = [p for p in sp if is_char_key(p["key"])]
    if len(char_sp) < 100:
        continue
    # Split session into quartiles
    q_size = len(char_sp) // 4
    quartile_wpms = []
    for q in range(4):
        start_idx = q * q_size
        end_idx = start_idx + q_size if q < 3 else len(char_sp)
        q_presses = char_sp[start_idx:end_idx]
        q_segs = compute_wpm_segments(q_presses)
        q_chars = sum(s[0] for s in q_segs)
        q_ms = sum(s[1] for s in q_segs)
        if q_ms > 0:
            q_wpm = (q_chars / 5) / (q_ms / 1000 / 60)
            quartile_wpms.append(q_wpm)
        else:
            quartile_wpms.append(0)

    w(f"**Session {sid}:**")
    w()
    table_header(["Quartile", "WPM"])
    for i, qw in enumerate(quartile_wpms):
        label = ["Q1 (start)", "Q2", "Q3", "Q4 (end)"][i]
        table_row([label, f"{qw:.1f}"])

    if len(quartile_wpms) == 4 and quartile_wpms[0] > 0:
        change = ((quartile_wpms[3] - quartile_wpms[0]) / quartile_wpms[0]) * 100
        if change < -5:
            w(f"\nFatigue detected: {abs(change):.1f}% slowdown from start to end.")
        elif change > 5:
            w(f"\nWarm-up effect: {change:.1f}% speedup from start to end.")
        else:
            w(f"\nRelatively consistent speed (change: {change:+.1f}%).")
    w()

# ============================================================
# SECTION 8: Mouse behavior
# ============================================================
w("## 8. Mouse Behavior")
w()

cur.execute("SELECT event_type, COUNT(*) as c FROM mouse_events GROUP BY event_type")
mouse_types = {r["event_type"]: r["c"] for r in cur.fetchall()}

w(f"- **Total clicks**: {mouse_types.get('click', 0)}")
w(f"- **Total scrolls**: {mouse_types.get('scroll', 0)}")
w(f"- **Movement samples**: {mouse_types.get('move_sample', 0)}")
w()

# Click buttons breakdown
cur.execute("SELECT button, COUNT(*) as c FROM mouse_events WHERE event_type='click' GROUP BY button ORDER BY c DESC")
w("### Click Button Breakdown")
w()
table_header(["Button", "Count"])
for r in cur.fetchall():
    table_row([r["button"] or "unknown", r["c"]])
w()

# Keyboard-mouse context switches
# Merge keyboard and mouse events by timestamp, look for switches
cur.execute("""
    SELECT timestamp_ms, 'key' as src FROM keystrokes WHERE event_type='press'
    UNION ALL
    SELECT timestamp_ms, 'mouse' as src FROM mouse_events WHERE event_type IN ('click','scroll')
    ORDER BY timestamp_ms
""")
all_events = cur.fetchall()

context_switches = 0
last_src = None
mouse_gaps: list[float] = []  # time spent mousing between typing
in_mouse_phase = False
mouse_phase_start = 0.0

for ev in all_events:
    src = ev["src"]
    ts = ev["timestamp_ms"]
    if last_src and src != last_src:
        context_switches += 1
        if src == "mouse" and not in_mouse_phase:
            in_mouse_phase = True
            mouse_phase_start = ts
        elif src == "key" and in_mouse_phase:
            gap = ts - mouse_phase_start
            if 0 < gap < 60000:  # cap at 1 minute
                mouse_gaps.append(gap)
            in_mouse_phase = False
    last_src = src

w(f"- **Keyboard-mouse context switches**: {context_switches}")
if mouse_gaps:
    w(f"- **Average mouse interlude duration**: {statistics.mean(mouse_gaps)/1000:.2f} seconds")
    w(f"- **Median mouse interlude duration**: {statistics.median(mouse_gaps)/1000:.2f} seconds")
w()

# ============================================================
# SECTION 9: Window context
# ============================================================
w("## 9. Window Context Analysis")
w()

cur.execute("""
    SELECT process_name, window_title, started_ms, ended_ms
    FROM window_activity
    WHERE ended_ms IS NOT NULL
""")
filtered_windows = [
    r for r in cur.fetchall()
    if not is_game(r["process_name"])
    and not is_idle_process(r["process_name"])
    and not is_idle_window(r["window_title"], r["started_ms"], r["ended_ms"])
]

app_totals: dict[str, list[float]] = defaultdict(list)
for r in filtered_windows:
    app_totals[r["process_name"]].append(r["ended_ms"] - r["started_ms"])

w("### Time Spent Per Application (games + idle New Tab excluded)")
w()
table_header(["Application", "Segments", "Total Time (min)"])
for app, durs in sorted(app_totals.items(), key=lambda x: -sum(x[1])):
    mins = sum(durs) / 1000 / 60
    if mins > 0:
        table_row([app, len(durs), f"{mins:.1f}"])
w()

# Typing speed per application
w("### Typing Speed by Application (top apps)")
w()

# For each window activity segment, count keypresses that fall within it
windows = filtered_windows

import bisect
app_keypress_times: dict[str, list[float]] = defaultdict(list)
press_ts_only = [p["timestamp_ms"] for p in char_presses]

for wnd in windows:
    app = wnd["process_name"]
    ws = wnd["started_ms"]
    we = wnd["ended_ms"]
    left_idx = bisect.bisect_left(press_ts_only, ws)
    right_idx = bisect.bisect_right(press_ts_only, we)
    if right_idx > left_idx:
        app_keypress_times[app].extend(press_ts_only[left_idx:right_idx])

table_header(["Application", "Keypresses", "Active Typing (min)", "WPM"])
app_wpm_data = []
for app, timestamps in sorted(app_keypress_times.items(), key=lambda x: -len(x[1])):
    if len(timestamps) < 20:
        continue
    timestamps.sort()
    # Compute active typing time (exclude >5s pauses)
    active_ms = 0
    chars = 0
    for i in range(1, len(timestamps)):
        gap = timestamps[i] - timestamps[i - 1]
        if gap < PAUSE_THRESHOLD_MS:
            active_ms += gap
            chars += 1
    if active_ms > 5000:  # at least 5s
        wpm = (chars / 5) / (active_ms / 1000 / 60)
        active_min = active_ms / 1000 / 60
        app_wpm_data.append((app, len(timestamps), active_min, wpm))
        table_row([app, len(timestamps), f"{active_min:.1f}", f"{wpm:.1f}"])
w()

# Window switching frequency (filtered)
sorted_windows = sorted(filtered_windows, key=lambda r: r["started_ms"])
switch_count = 0
prev = None
for r in sorted_windows:
    if prev is not None and r["process_name"] != prev:
        switch_count += 1
    prev = r["process_name"]
total_session_min = (
    (sorted_windows[-1]["ended_ms"] - sorted_windows[0]["started_ms"]) / 1000 / 60
    if sorted_windows else 1
)

w(f"- **Total window switches**: {switch_count}")
w(f"- **Window switches per minute**: {switch_count / total_session_min:.2f}")
w()

# ============================================================
# SECTION 10: Actionable Recommendations
# ============================================================
w("## 10. Actionable Recommendations")
w()

w("### Priority 1: Speed Improvement")
w()

# Top 5 bigrams to practice (slowest common ones)
common_slow = [(bg, vals) for bg, vals in qualified_bg.items() if len(vals) >= 10]
common_slow.sort(key=lambda x: statistics.median(x[1]), reverse=True)

w("**Top 5 bigrams to practice** (common but slow):")
w()
table_header(["Bigram", "Occurrences", "Median Latency (ms)", "Target Latency (ms)"])
for bg, vals in common_slow[:5]:
    med = statistics.median(vals)
    target = max(med * 0.6, med_lat)  # aim for 40% improvement or median
    table_row([f"`{bg}`", len(vals), f"{med:.0f}", f"{target:.0f}"])
w()

w("### Priority 2: Error Reduction")
w()

# Most error-prone keys
if error_rate < 3:
    w(f"Your error rate is {error_rate:.1f}%. This is excellent -- well below the typical 5-8% range.")
elif error_rate < 6:
    w(f"Your error rate is {error_rate:.1f}%. This is in the normal range (5-8%). Some room for improvement.")
else:
    w(f"Your error rate is {error_rate:.1f}%. This is above average. Focus on accuracy before speed.")
w()

# Keys to focus on (most backspace-preceding)
top_error_keys = pre_backspace.most_common(5)
w("**Keys most often triggering corrections:**")
for key, cnt in top_error_keys:
    if key != "backspace":  # skip self-reference
        w(f"- `{key}` -- triggered {cnt} corrections")
w()

w("### Priority 3: Rhythm and Consistency")
w()
cv = std_lat / avg_lat * 100
if cv < 50:
    w(f"Your rhythm consistency (CV) is {cv:.0f}%. This is good -- relatively consistent typing rhythm.")
elif cv < 80:
    w(f"Your rhythm consistency (CV) is {cv:.0f}%. Moderate consistency. Practice typing at a steady pace.")
else:
    w(f"Your rhythm consistency (CV) is {cv:.0f}%. High variability. Try metronome-based typing exercises.")
w()

w("### Priority 4: Finger Balance")
w()
if overloaded:
    w("Your finger load is unbalanced. The following fingers are overloaded:")
    for f, c in sorted(overloaded, key=lambda x: -x[1]):
        w(f"- {f}: {c/total_lr*100:.1f}%")
    w()
    w("Consider whether keyboard shortcuts or text expansion could offload these fingers.")
else:
    w("Your finger load distribution looks balanced.")
w()

w("### Specific Drills")
w()
w("1. **Bigram practice**: Use keybr.com or typing.io to drill your slowest common bigrams")
w("2. **Burst typing**: Practice 30-second sprints to push peak WPM higher")
w("3. **Accuracy mode**: Do 10-minute sessions focusing purely on zero-backspace typing")
if same_finger_bgs:
    w(f"4. **Same-finger bigrams**: Practice alternating-hand words to reduce reliance on same-finger sequences")
    top_sf = same_finger_bgs[:3]
    for k1, k2, finger, cnt, med in top_sf:
        w(f"   - `{k1}{k2}` ({finger}, {med:.0f}ms median)")
w()

# Fatigue note
w("### Additional Notes")
w()
w(f"- You had {len(stumbles)} stumble events where latency spiked >3x the running average")
w(f"- Your keyboard-to-mouse context switches average {context_switches / total_session_min:.1f} per minute")
w(f"- Peak WPM of {peak_wpm:.0f} shows your potential -- close the gap to your average of {overall_wpm:.0f} WPM")
w()

# ============================================================
# Write report
# ============================================================
# Fix the w() call with end= parameter -- rewrite that line
# Actually the w function doesn't support end=, let me fix the inline text
final_text = "\n".join(report_lines)
# Fix the concatenation issue where "end=" was used
# Those lines will just have the text appended naturally

OUTPUT.write_text(final_text)
print(f"Report written to {OUTPUT}")
print(f"Report length: {len(report_lines)} lines, {len(final_text)} chars")
conn.close()
