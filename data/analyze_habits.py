#!/usr/bin/env python3
"""Clean work-habits analysis.

Filters out:
- Game processes (Steam, CS2, Geometry Dash, Playne, Turing Complete, EpicGamesLauncher)
- Idle "New Tab" windows lasting >5 min (these are computer-on-but-AFK time)

Retags chrome.exe windows whose title matches productive_titles in focus_config.json
as 'productive' instead of 'semi-productive'.
"""

import json
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = "/tmp/keylog_frozen.db"
CONFIG_PATH = Path("/home/carlunpen/keylogger/data/focus_config.json")
OUTPUT = Path("/home/carlunpen/keylogger/data/work_habits_report_clean.md")

GAME_PROCESSES = {
    # launchers
    "steam", "steamwebhelper", "steam.exe", "steamwebhelper.exe",
    "epicgameslauncher", "epicgameslauncher.exe",
    "riot client.exe", "bakkesmod.exe",
    # FPS / multiplayer
    "cs2.exe", "csgo.exe", "cstrike_win64.exe", "hl.exe",
    "valorant-win64-shipping.exe", "rocketleague.exe", "forhonor.exe",
    "fpsaimtrainer-win64-shipping.exe",
    # rhythm / casual / indie
    "osu!.exe", "mcengine_dx11.exe",
    "geometrydash.exe", "thronefall.exe", "trombonechamp.exe",
    "playne-win64-shipping.exe",
    "i am your beast.exe", "legostarwarssaga.exe", "legoclonewars.exe",
    "robloxplayerbeta.exe",
    "mc-webview-cnt.exe",  # Minecraft launcher
    # puzzle
    "turing complete.exe",
}
IDLE_PROCESSES = {
    "lockapp.exe",  # Windows lock screen
    "applicationframehost.exe",  # idle uwp host frame
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "splashscreen.exe",
    "openwith.exe",
    "ui32.exe",
    "glorious core.exe",
    "update.exe",
    "phoneexperiencehost.exe",
}
IDLE_TITLE_SUBSTRINGS = ["new tab"]
IDLE_MIN_DURATION_MS = 5 * 60 * 1000

ENT_TITLES = ["youtube", "twitch", "netflix", "tiktok", "reddit", "twitter",
              "instagram", "friday night funkin"]
SOCIAL_PROCESSES = {"discord.exe", "discord"}

cfg = json.loads(CONFIG_PATH.read_text())
PRODUCTIVE_TITLES = [t.lower() for t in cfg["productive_titles"]]
PRODUCTIVE_APPS = {a.lower() for a in cfg["productive_apps"]} | {a.lower() + ".exe" for a in cfg["productive_apps"]}

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()


def is_game(p: str) -> bool:
    return (p or "").lower() in GAME_PROCESSES


def is_idle_process(p: str) -> bool:
    return (p or "").lower() in IDLE_PROCESSES


def is_idle_window(title: str, started_ms: float, ended_ms: float) -> bool:
    if not title or ended_ms is None or started_ms is None:
        return False
    if (ended_ms - started_ms) < IDLE_MIN_DURATION_MS:
        return False
    t = title.lower()
    return any(sub in t for sub in IDLE_TITLE_SUBSTRINGS)


def categorize(process: str, title: str) -> str:
    p = (process or "").lower()
    t = (title or "").lower()
    if is_game(p):
        return "game"
    if is_idle_window(title, 0, 999_999_999):  # only used for already-filtered rows
        return "idle"
    if any(et in t for et in ENT_TITLES):
        return "entertainment"
    if p in SOCIAL_PROCESSES:
        return "social"
    if any(pt in t for pt in PRODUCTIVE_TITLES):
        return "productive"
    if p in PRODUCTIVE_APPS:
        return "productive"
    if p in {"chrome.exe", "msedge.exe", "firefox.exe"}:
        return "semi-productive"
    if p in {"explorer.exe", "snippingtool.exe", "searchhost.exe", "cluely.exe"}:
        return "utility"
    return "semi-productive"


cur.execute("""
    SELECT id, session_id, process_name, window_title, started_ms, ended_ms
    FROM window_activity
    WHERE ended_ms IS NOT NULL
    ORDER BY started_ms
""")
raw_windows = cur.fetchall()
raw_total_ms = sum((r["ended_ms"] - r["started_ms"]) for r in raw_windows)

windows = [
    dict(r) for r in raw_windows
    if not is_game(r["process_name"])
    and not is_idle_process(r["process_name"])
    and not is_idle_window(r["window_title"], r["started_ms"], r["ended_ms"])
]
for w in windows:
    w["category"] = categorize(w["process_name"], w["window_title"])

excluded_segments = len(raw_windows) - len(windows)

# Build excluded ranges for keypress filtering
EXCLUDE_RANGES = sorted(
    (r["started_ms"], r["ended_ms"])
    for r in raw_windows
    if is_game(r["process_name"])
    or is_idle_process(r["process_name"])
    or is_idle_window(r["window_title"], r["started_ms"], r["ended_ms"])
)
_EX_STARTS = [s for s, _ in EXCLUDE_RANGES]


def in_excluded(ts: float) -> bool:
    import bisect
    idx = bisect.bisect_right(_EX_STARTS, ts) - 1
    if idx < 0:
        return False
    s, e = EXCLUDE_RANGES[idx]
    return s <= ts <= e


cur.execute("SELECT timestamp_ms, key FROM keystrokes WHERE event_type='press' ORDER BY timestamp_ms")
raw_keys = cur.fetchall()
keys = [r for r in raw_keys if not in_excluded(r["timestamp_ms"])]

cur.execute("SELECT timestamp_ms FROM mouse_events WHERE event_type IN ('click','scroll') ORDER BY timestamp_ms")
raw_mouse = [r["timestamp_ms"] for r in cur.fetchall()]
mouse = [t for t in raw_mouse if not in_excluded(t)]

# Merge keys + mouse into one activity stream
import bisect as _b
activity_ts = sorted([k["timestamp_ms"] for k in keys] + mouse)

# Window lookup (used by all activity-based sections)
sorted_windows = sorted(windows, key=lambda w: w["started_ms"])
window_starts = [w["started_ms"] for w in sorted_windows]


def find_window(ts: float):
    idx = _b.bisect_right(window_starts, ts) - 1
    if idx < 0:
        return None
    w = sorted_windows[idx]
    if w["started_ms"] <= ts <= w["ended_ms"]:
        return w
    return None

# Active time: sum of gaps <2 min between consecutive activity events.
# This is the methodology fix -- window durations lie because windows stay open while you AFK.
ACTIVE_GAP_MS = 2 * 60 * 1000
active_ms = 0.0
for i in range(1, len(activity_ts)):
    g = activity_ts[i] - activity_ts[i - 1]
    if g < ACTIVE_GAP_MS:
        active_ms += g
filtered_total_ms = active_ms

# ============================================================
# Focus blocks: derived from activity stream.
# A block = continuous activity in one app where every gap is <2 min.
# Block ends when (a) idle gap >=2 min, or (b) app changes between events.
# ============================================================
focus_blocks: list[tuple[str, float, float, int]] = []
if activity_ts:
    cur_w = find_window(activity_ts[0])
    cur_app = cur_w["process_name"] if cur_w else None
    block_start = activity_ts[0]
    block_end = activity_ts[0]
    block_events = 1
    for i in range(1, len(activity_ts)):
        ts = activity_ts[i]
        g = ts - activity_ts[i - 1]
        w = find_window(ts)
        app = w["process_name"] if w else None
        if g >= ACTIVE_GAP_MS or app != cur_app:
            if cur_app is not None and block_events >= 2:
                focus_blocks.append((cur_app, block_start, block_end, block_events))
            cur_app = app
            block_start = ts
            block_events = 1
        else:
            block_events += 1
        block_end = ts
    if cur_app is not None and block_events >= 2:
        focus_blocks.append((cur_app, block_start, block_end, block_events))

block_durations = [(b[2] - b[1]) / 1000 for b in focus_blocks]

# Switches = transitions between consecutive focus blocks (already separated by app change or >2min idle)
# We want app-change switches specifically, not idle gaps.
switches = 0
for i in range(1, len(focus_blocks)):
    prev_app = focus_blocks[i - 1][0]
    cur_app = focus_blocks[i][0]
    gap = focus_blocks[i][1] - focus_blocks[i - 1][2]
    if prev_app != cur_app and gap < ACTIVE_GAP_MS:
        switches += 1

total_min = filtered_total_ms / 1000 / 60

# ============================================================
# Time by category / per-app: attribute each <2min gap to the
# window that contains the gap's start timestamp.
# ============================================================
cat_ms: Counter = Counter()
app_ms: Counter = Counter()
for i in range(1, len(activity_ts)):
    g = activity_ts[i] - activity_ts[i - 1]
    if g >= ACTIVE_GAP_MS:
        continue
    w = find_window(activity_ts[i - 1])
    if w is None:
        continue
    cat_ms[w["category"]] += g
    app_ms[w["process_name"]] += g

# ============================================================
# Flow periods (3+ min of activity at <30s gaps, includes typing+clicks)
# ============================================================
def find_flow_periods(activity: list[float]):
    flows = []
    if len(activity) < 30:
        return flows
    seg_start = 0
    n = len(activity)
    for i in range(1, n + 1):
        is_break = i == n or (activity[i] - activity[i - 1] > 30000)
        if is_break:
            seg_len = i - seg_start
            if seg_len >= 30:
                duration_min = (activity[i - 1] - activity[seg_start]) / 1000 / 60
                if duration_min >= 3:
                    flows.append((activity[seg_start], duration_min, seg_len))
            seg_start = i
    return flows


flows = find_flow_periods(activity_ts)
flow_total_min = sum(f[1] for f in flows)

# ============================================================
# Time-of-day (UTC hour buckets) - derived from active time
# ============================================================
hour_keys: Counter = Counter()
hour_active_ms: Counter = Counter()
for k in keys:
    ts = datetime.fromtimestamp(k["timestamp_ms"] / 1000, tz=timezone.utc)
    hour_keys[ts.hour] += 1
for i in range(1, len(activity_ts)):
    g = activity_ts[i] - activity_ts[i - 1]
    if g < ACTIVE_GAP_MS:
        hr = datetime.fromtimestamp(activity_ts[i - 1] / 1000, tz=timezone.utc).hour
        hour_active_ms[hr] += g

# ============================================================
# Discord usage (focus blocks where app == discord)
# ============================================================
discord_blocks = [b for b in focus_blocks if (b[0] or "").lower() in SOCIAL_PROCESSES]
discord_durations_s = [(b[2] - b[1]) / 1000 for b in discord_blocks]

# ============================================================
# Ping-pong: A->B->A within 2 min using focus blocks
# ============================================================
pingpong: Counter = Counter()
for i in range(2, len(focus_blocks)):
    a = focus_blocks[i - 2][0]
    b = focus_blocks[i - 1][0]
    c = focus_blocks[i][0]
    if a == c and a != b:
        gap = (focus_blocks[i][1] - focus_blocks[i - 1][2]) / 1000
        if 0 <= gap <= 60:
            key = tuple(sorted([a, b]))
            pingpong[key] += 1

# ============================================================
# Build report
# ============================================================
lines = []


def w(s=""):
    lines.append(s)


w("# Work Habits Analysis (Cleaned)")
w()
w(f"*Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}*")
w()
w("**Methodology:**")
w(f"- **Active time** = sum of <2 min gaps between consecutive keystroke or mouse events.")
w(f"  Idle time when no input is happening is excluded automatically -- a window left open while AFK doesn't count.")
w(f"- Filters: games (osu, Roblox, Valorant, etc), Windows lock/system idle processes, idle 'New Tab' >5min.")
w(f"- Chrome windows with productive titles (GitHub, Linear, Claude, Gmail, etc.) retagged as productive.")
w()
w(f"**Active time (cleaned)**: {filtered_total_ms/1000/60:.1f} min ({filtered_total_ms/1000/3600:.2f} hrs)")
w(f"**Cleaned keystrokes**: {len(keys):,} | **Cleaned mouse events**: {len(mouse):,}")
w(f"**Window segments dropped**: {excluded_segments} (games + idle process windows)")
w(f"**Keypresses dropped**: {len(raw_keys) - len(keys)} ({(len(raw_keys) - len(keys))/len(raw_keys)*100:.1f}%)")
w()
w("---")
w()

# Section 1: Focus blocks
w("## 1. Focus Blocks (Cleaned)")
w()
w(f"- **Total blocks**: {len(focus_blocks)}")
if block_durations:
    w(f"- **Average block**: {statistics.mean(block_durations):.1f}s ({statistics.mean(block_durations)/60:.2f} min)")
    w(f"- **Median block**: {statistics.median(block_durations):.1f}s ({statistics.median(block_durations)/60:.2f} min)")
    w(f"- **Longest block**: {max(block_durations)/60:.1f} min")
    w(f"- **Blocks >5 min**: {sum(1 for d in block_durations if d > 300)}")
    w(f"- **Blocks >30 min**: {sum(1 for d in block_durations if d > 1800)}")
    w(f"- **Blocks >90 min**: {sum(1 for d in block_durations if d > 5400)}")
w()
w("### Top 10 Longest Real Focus Blocks (active typing/clicking only)")
w()
w("| App | Duration (min) | Events | Start (UTC) |")
w("| --- | --- | --- | --- |")
for app, s, e, ev in sorted(focus_blocks, key=lambda x: -(x[2] - x[1]))[:10]:
    dur = (e - s) / 1000 / 60
    start_str = datetime.fromtimestamp(s / 1000, tz=timezone.utc).strftime("%m-%d %H:%M")
    w(f"| {app} | {dur:.1f} | {ev} | {start_str} |")
w()

# Section 2: Time by category
w("## 2. Time By Category (Games Excluded, Chrome-Productive Retagged)")
w()
w("| Category | Min | % of cleaned time |")
w("| --- | --- | --- |")
for cat, ms in cat_ms.most_common():
    mins = ms / 1000 / 60
    pct = ms / filtered_total_ms * 100
    w(f"| {cat} | {mins:.1f} | {pct:.1f}% |")
w()

# Section 3: Per-app
w("## 3. Time Per Application")
w()
w("| App | Min | % |")
w("| --- | --- | --- |")
for app, ms in sorted(app_ms.items(), key=lambda x: -x[1]):
    mins = ms / 1000 / 60
    if mins < 0.5:
        continue
    pct = ms / filtered_total_ms * 100
    w(f"| {app} | {mins:.1f} | {pct:.1f}% |")
w()

# Section 4: Switches
w("## 4. Context Switching (Cleaned)")
w()
w(f"- **Total switches**: {switches}")
w(f"- **Switches per hour**: {switches / (total_min / 60):.1f}")
w()

# Section 5: Flow
w("## 5. Flow Periods")
w()
w(f"- **Flow periods**: {len(flows)}")
w(f"- **Total flow time**: {flow_total_min:.1f} min ({flow_total_min/total_min*100:.1f}% of cleaned time)")
if flows:
    w(f"- **Average flow duration**: {statistics.mean([f[1] for f in flows]):.1f} min")
    w(f"- **Longest flow**: {max(f[1] for f in flows):.1f} min")
w()

# Section 6: Time of day
w("## 6. Time-of-Day Pattern (UTC -- WSL2 = UTC, your local CT = UTC-5/6)")
w()
w("| Hour (UTC) | Hour (CT) | Active min | Keystrokes |")
w("| --- | --- | --- | --- |")
for h in sorted(set(hour_keys.keys()) | set(hour_active_ms.keys())):
    am = hour_active_ms.get(h, 0) / 1000 / 60
    ct = (h - 5) % 24  # CDT is UTC-5
    w(f"| {h:02d}:00 | {ct:02d}:00 | {am:.1f} | {hour_keys.get(h, 0)} |")
w()

# Section 7: Discord
w("## 7. Discord Usage")
w()
w(f"- **Visits**: {len(discord_blocks)}")
if discord_durations_s:
    total_disc_min = sum(discord_durations_s) / 60
    w(f"- **Total time**: {total_disc_min:.1f} min")
    w(f"- **Median visit**: {statistics.median(discord_durations_s):.0f}s")
    w(f"- **Quick checks (<30s)**: {sum(1 for d in discord_durations_s if d < 30)}")
    w(f"- **Long visits (>5min)**: {sum(1 for d in discord_durations_s if d > 300)}")
w()

# Section 8: Ping-pong
w("## 8. Ping-Pong (rapid back-and-forth within 30s)")
w()
w("| App Pair | Count |")
w("| --- | --- |")
for (a, b), c in pingpong.most_common(10):
    w(f"| {a} <-> {b} | {c} |")
w()

# Section 9: Verdict
w("## 9. Cleaned Focus Score")
w()
median_block_min = statistics.median(block_durations) / 60 if block_durations else 0
avg_block_min = statistics.mean(block_durations) / 60 if block_durations else 0
sw_per_hour = switches / (total_min / 60) if total_min > 0 else 0
prod_pct = cat_ms.get("productive", 0) / filtered_total_ms * 100 if filtered_total_ms else 0
flow_per_hour = len(flows) / (total_min / 60) if total_min > 0 else 0


def score_block(v, low, high):
    if v >= high:
        return 25
    if v <= low:
        return 0
    return int((v - low) / (high - low) * 25)


def score_switches(v):
    if v <= 10:
        return 25
    if v >= 30:
        return 0
    return int((30 - v) / 20 * 25)


score_focus_block = score_block(avg_block_min, 1, 25)
score_switch = score_switches(sw_per_hour)
score_prod = score_block(prod_pct, 10, 65)
score_flow = min(25, int(flow_per_hour * 10))
total_score = score_focus_block + score_switch + score_prod + score_flow

w(f"| Component | Score | Value |")
w(f"| --- | --- | --- |")
w(f"| Focus block length | {score_focus_block}/25 | avg {avg_block_min:.1f} min, median {median_block_min:.2f} min |")
w(f"| Switch rate | {score_switch}/25 | {sw_per_hour:.1f}/hr |")
w(f"| Productive % | {score_prod}/25 | {prod_pct:.1f}% |")
w(f"| Flow frequency | {score_flow}/25 | {flow_per_hour:.2f}/hr |")
w(f"| **TOTAL** | **{total_score}/100** | |")
w()

OUTPUT.write_text("\n".join(lines))
print(f"Wrote {OUTPUT}")
print(f"Cleaned: {filtered_total_ms/1000/60:.1f} min, {len(keys)} keys, {switches} switches, {len(flows)} flows, score {total_score}/100")
print(f"Excluded: {excluded_segments} segments, {len(raw_keys) - len(keys)} keys")
conn.close()
