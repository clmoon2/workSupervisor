# Keybr.com and Adaptive Typing Analysis -- Comprehensive Research

> Generated 2026-03-28 via source code analysis (GitHub: aradzie/keybr.com) and web research.

---

## Table of Contents

1. [How Keybr.com Works -- Deep Dive](#1-how-keybrcom-works----deep-dive)
2. [Metrics That Matter for Typing Improvement](#2-metrics-that-matter-for-typing-improvement)
3. [Other Typing Analysis Tools and Approaches](#3-other-typing-analysis-tools-and-approaches)
4. [Academic and Community Knowledge on Typing Improvement](#4-academic-and-community-knowledge-on-typing-improvement)
5. [What a Keylogger Needs to Capture for Keybr-Style Analysis](#5-what-a-keylogger-needs-to-capture-for-keybr-style-analysis)

---

## 1. How Keybr.com Works -- Deep Dive

### 1.1 Architecture Overview

Keybr.com is a fully open-source TypeScript/React application (https://github.com/aradzie/keybr.com). The codebase is organized as a monorepo with ~50 packages. The core adaptive typing system spans these packages:

- **keybr-lesson** -- Lesson generation, key introduction algorithm, learning rate estimation
- **keybr-textinput** -- Real-time keystroke processing, step recording, histogram generation
- **keybr-result** -- Per-key statistics accumulation, filtered time-to-type tracking
- **keybr-phonetic-model** -- Language-specific Markov chain word generation with letter filtering
- **keybr-math** -- Exponential smoothing filter, polynomial regression, statistical utilities

### 1.2 The Adaptive Algorithm (Source Code Analysis)

The core adaptive logic lives in `GuidedLesson.update()` in `packages/keybr-lesson/lib/guided.ts`. Here is exactly how it works:

#### Step 1: Letter Ordering

Letters are ordered by frequency in the target language (e.g., English: E, T, A, O, I, N, S, H, R...). There is an optional "keyboard order" mode that weights by physical keyboard position instead.

```
// From guided.ts
Letter.frequencyOrder(letters)       // default: language frequency
Letter.weightedFrequencyOrder(...)   // optional: keyboard-weighted
```

#### Step 2: Confidence Scoring

Each letter gets a **confidence score** calculated as the ratio of the target time-to-type divided by the user's actual (filtered) time-to-type:

```
confidence = speedToTime(targetSpeed) / timeToType
```

Where `speedToTime(v) = 1000 / (v / 60)` -- converts characters-per-minute to milliseconds-per-character. The default target speed is **175 CPM** (configurable from 75 to 750 CPM), which equals a target time-to-type of ~343ms per character.

- **confidence >= 1.0** means you type that key at or above the target speed
- **confidence < 1.0** means you are below target for that key
- **confidence = null** means no data yet (key never practiced)

The `timeToType` value is smoothed using an **exponential moving average (EMA)** with alpha=0.1:

```
filtered = 0.1 * newSample + 0.9 * previousFiltered
```

This heavily weights historical performance, preventing single fast/slow samples from causing wild swings. The system also tracks `bestTimeToType` (the best EMA value ever achieved).

#### Step 3: Progressive Key Introduction

The algorithm starts with the first `minSize=6` most frequent letters always included. Then it walks through the frequency-ordered letter list and decides whether to include each letter based on these rules (in order):

1. **Minimum alphabet**: First 6 letters are always included
2. **Maximum alphabet size**: The `alphabetSize` setting (0-1 range) controls how many letters can be unlocked at once beyond the minimum
3. **Confident keys always included**: If a key's `bestConfidence >= 1.0`, it stays included forever
4. **Gate check for new keys**: A new key is only introduced when ALL currently included keys meet the confidence threshold

There are two modes for the gate check:
- **Default mode** (`recoverKeys=false`): Uses `bestConfidence` -- once a key has EVER reached the target speed, it counts as "passed"
- **Recover mode** (`recoverKeys=true`): Uses current `confidence` -- keys must CURRENTLY be at target speed, so regression causes the system to hold off on new keys

#### Step 4: Focus Key Selection (Weakness Targeting)

After determining which keys are included, the algorithm identifies the **weakest key** -- the included key with the lowest confidence score -- and marks it as the "focused" key:

```
weakestKeys = includedKeys
  .filter(key => confidence(key) < 1)
  .sort((a, b) => confidenceOf(a) - confidenceOf(b))
// Focus on weakestKeys[0]
```

This focused key directly controls word generation.

#### Step 5: Word Generation with Phonetic Model

Keybr generates words using a **Markov chain transition table** trained on language corpora. The critical filter mechanism:

1. The `Filter` class restricts which characters can appear in generated words to only the included keys
2. The `focusedCodePoint` ensures the focused (weakest) key appears in **every generated word**
3. The phonetic model uses **prefix seeding** -- it pre-computes all valid prefixes containing the focused letter and randomly selects one as a word start
4. As each character is generated, the model filters the transition table to only allow included letters, then samples by frequency
5. Space character frequency is boosted by `1.3^wordLength` to keep words reasonably short (3-10 chars)

The result: pronounceable pseudo-words where the weakest key appears in every word, surrounded by only the keys the user has unlocked. If `naturalWords` is enabled, keybr also looks up real dictionary words matching the filter and mixes them in (minimum 15 words in the pool, padded with pseudo-words if needed).

### 1.3 What Metrics Keybr Tracks

#### Per-Keystroke (Step) Data

Each keystroke generates a `Step` record:
- `timeStamp` -- absolute timestamp of the keystroke
- `codePoint` -- which character was typed
- `timeToType` -- time since previous keystroke (inter-key interval)
- `typo` -- boolean indicating whether this was an error

#### Per-Key (Histogram Sample) Data

After each lesson, keystrokes are aggregated per character into a `Sample`:
- `codePoint` -- the character
- `hitCount` -- number of times this character was typed
- `missCount` -- number of times this character was mistyped
- `timeToType` -- average time-to-type for correct hits of this character

Time-to-type validation bounds: minimum 40ms (300 WPM / 1500 CPM cap), maximum 12000ms (1 WPM / 5 CPM floor). Samples outside these bounds are discarded as invalid.

#### Per-Key Running Statistics (KeyStats)

Across all lessons, each key accumulates:
- `samples[]` -- full history of per-lesson statistics including:
  - `index` -- lesson number
  - `timeStamp` -- when the lesson occurred
  - `hitCount` / `missCount` -- per-lesson hit/miss counts
  - `timeToType` -- raw average for that lesson
  - `filteredTimeToType` -- EMA-smoothed value
- `timeToType` -- current EMA-filtered time-to-type (most recent smoothed value)
- `bestTimeToType` -- best EMA value ever achieved

#### Per-Lesson (Result) Data

Each completed lesson produces:
- `length` -- number of characters typed
- `time` -- total time in milliseconds
- `errors` -- number of typo characters
- `speed` -- characters per minute: `(length / (time/1000)) * 60`
- `accuracy` -- `(length - errors) / length`
- `score` -- `(speed * complexity) / (errors + 1) * (length / 50)` where complexity is the number of distinct characters
- `histogram` -- full per-character breakdown

#### Aggregate Statistics (SummaryStats)

Across all sessions:
- `count` -- total lessons completed
- `time` -- total practice time
- For speed, accuracy, and score: `last`, `delta` (vs. average), `min`, `max`, `avg`

#### Accuracy Streaks

Three streak levels are tracked:
- **Level 1**: 100% accuracy streak
- **Level 2**: 97%+ accuracy streak
- **Level 3**: 95%+ accuracy streak

#### Learning Rate Estimation

Using the last 30 samples (or latest continuous session), keybr fits a **polynomial regression** to the speed-over-time data:
- Linear fit for <10 samples
- Quadratic fit for 10-20 samples
- Cubic fit for 20+ samples
- R-squared threshold of 0.5 for confidence
- Calculates `learningRate` (derivative at current position) and `remainingLessons` (projected lessons to reach target speed, max 50)

### 1.4 Error Handling and Recovery

The `TextInput` class has sophisticated error handling:

- **Typo detection**: When typed character does not match expected character
- **Backspace tracking**: `clearChar` and `clearWord` input types mark the typo flag
- **Auto-recovery for replaced characters**: If user types wrong char but next 3 chars match, it auto-recovers (marks the wrong char as typo, accepts the following chars)
- **Auto-recovery for skipped characters**: If user skips a char but next 3 chars match shifted by one position, it auto-recovers
- **Space-skip-word**: If enabled, pressing space mid-word skips to the next word (all skipped chars marked as typos)
- **Garbage buffer**: Up to 10 wrong characters buffered for forgive-errors mode

### 1.5 Lesson Types

Beyond the core Guided mode:
- **Word List** -- common words from a configurable list (10-1000 words)
- **Books** -- passages from literature (e.g., Alice in Wonderland)
- **Custom Text** -- user-provided text
- **Numbers** -- numeric typing practice (with Benford's law distribution option)
- **Code** -- programming language syntax (HTML, CSS, JS, etc.)

---

## 2. Metrics That Matter for Typing Improvement

### 2.1 Core Speed Metrics

| Metric | What It Measures | Why It Matters |
|--------|-----------------|----------------|
| **WPM (Words Per Minute)** | Overall throughput, typically 1 word = 5 characters | Universal benchmark, but hides per-key weakness |
| **CPM (Characters Per Minute)** | Raw character throughput | More precise than WPM, language-independent |
| **Per-Key Time-to-Type** | Average inter-key interval for each specific character | Identifies exactly which keys are slow |
| **Per-Key Filtered Time-to-Type** | EMA-smoothed per-key speed | Removes noise, shows true performance trend |
| **Bigram Speed** | Time to type specific two-character sequences | Reveals transition bottlenecks (e.g., "th", "qu") |
| **Trigram Speed** | Time for three-character sequences | Captures more complex movement patterns |

### 2.2 Accuracy Metrics

| Metric | What It Measures | Why It Matters |
|--------|-----------------|----------------|
| **Overall Accuracy** | `(correct chars) / (total chars)` | Primary quality indicator |
| **Per-Key Error Rate** | `missCount / hitCount` per character | Pinpoints exactly which keys cause errors |
| **Error Pattern Analysis** | Which keys are confused with which | Reveals systematic finger misplacements |
| **Backspace Frequency** | How often backspace is pressed | Proxy for real-world error correction cost |
| **Accuracy Streaks** | Consecutive lessons at 95%/97%/100% accuracy | Measures consistency, not just average |

### 2.3 Consistency and Flow Metrics

| Metric | What It Measures | Why It Matters |
|--------|-----------------|----------------|
| **Coefficient of Variation** | Standard deviation / mean of inter-key intervals | Low CV = smooth, rhythmic typing |
| **Hesitation Time** | Unusually long pauses before specific keys | Indicates keys requiring conscious thought |
| **Speed Variance Across Lessons** | How much WPM fluctuates session to session | Stable performance > occasional peaks |
| **Same-Finger Bigram Speed** | Speed of consecutive keys typed with the same finger | These are the biggest physical bottleneck |
| **Hand Alternation Rate** | Percentage of keystrokes that alternate hands | Higher alternation generally = faster typing |
| **Finger Travel Distance** | Physical distance fingers move per keystroke | Relevant for layout optimization |

### 2.4 Learning and Progress Metrics

| Metric | What It Measures | Why It Matters |
|--------|-----------------|----------------|
| **Learning Rate** | Speed improvement per lesson (derivative of polynomial fit) | Quantifies improvement trajectory |
| **Remaining Lessons to Target** | Projected lessons to reach target speed | Motivational and planning tool |
| **Confidence per Key** | Target speed / actual speed ratio | Binary "mastered or not" for each key |
| **Best-Ever Performance** | Peak filtered speed for each key | Establishes known capability ceiling |
| **Session Detection** | Identifying practice breaks vs. continuous sessions | Learning rate calculations need continuous data |

### 2.5 Community Consensus on Most Impactful Metrics

Based on research from typing communities (Colemak forums, Reddit r/typing, DreymaR's Big Bag):

1. **Accuracy first, speed second** -- "50 WPM at 98% accuracy is better than 60 WPM at 85% accuracy" is the widely held view. Building correct muscle memory matters more than raw speed.

2. **Per-key time-to-type is the most actionable metric** -- Overall WPM hides weakness. If your 'b' key takes 600ms while everything else is 200ms, drilling 'b' gives outsized returns.

3. **Same-finger bigrams are the #1 physical bottleneck** -- Consecutive keys typed with the same finger (e.g., "ed", "un" on QWERTY) are universally identified as the biggest speed limiter.

4. **Consistency/rhythm matters more than peak speed** -- Smooth, even typing with low variance is better than bursting fast on easy sequences and stalling on hard ones.

5. **Bigram speed is more predictive than single-key speed** -- Your typing speed on real text is determined more by how fast you can transition between key pairs than by individual key response time.

---

## 3. Other Typing Analysis Tools and Approaches

### 3.1 Monkeytype

**What it tracks:**
- WPM (raw and adjusted)
- Accuracy percentage
- Per-test keystroke count
- Real-time speed graph during test (WPM over time within a single test)
- Historical progress graphs
- Consistency metric (coefficient of variation)
- Error distribution
- Test replays

**What it does NOT track (compared to keybr):**
- No per-key time-to-type analysis
- No adaptive letter introduction
- No bigram/trigram speed breakdown (natively)
- No weakness-focused lesson generation

**Strengths:** Massive customization (themes, test modes, languages), competitive leaderboards, clean UI. Data export enables custom analysis via Python scripts.

**Source:** https://monkeytype.com/, https://monkey-types.com/does-monkeytype-provide-typing-statistics-and-analytics/

### 3.2 TypeRacer

**What it tracks:**
- Registered WPM (lag-adjusted, anti-cheat)
- Unlagged WPM (actual speed, visible in replays)
- Accuracy percentage
- Points: `words_typed * typing_speed_wps`
- Race history and per-text performance
- Leaderboards: all-time average, last-10 average, race count

**Unique aspects:**
- Competitive multiplayer focus
- Real text passages (quotes, literature)
- Anti-cheat measures that distinguish registered vs. actual speed
- Third-party analytics: TypeRacerData.com, TypingStats.com

**Source:** https://blog.typeracer.com/2017/07/26/introducing-points-and-competitions/, https://typeracerdata.com/

### 3.3 TypingClub

**What it tracks:**
- WPM and accuracy per lesson
- Per-key color-coded performance diagrams
- Finger usage tracking (which fingers you actually use)
- Error patterns
- Consistency scores
- Progress through curriculum milestones

**Approach:** Structured curriculum with adaptive difficulty. Monitors performance and adjusts challenge level. More education-focused than competitive.

**Source:** https://www.typingclub.com/, https://s.typingclub.com/docs/user-guide/class-preparation/track-student-progress.html

### 3.4 Amphetype

Community-favorite analysis tool (not a trainer itself). Tracks:
- Per-bigram and per-trigram speed
- Per-key latency distributions
- Same-finger bigram identification
- Detailed performance breakdowns on custom text
- Historical trend analysis

Used heavily in the Colemak/alternative keyboard layout community for identifying layout-specific bottlenecks.

**Source:** https://forum.colemak.com/topic/2201-training-with-amphetype/

### 3.5 Ngram Type

**What it tracks:**
- Bigram and trigram performance specifically
- Auto-generated lessons from N-gram frequency data
- Minimum performance thresholds before advancing

**Approach:** Similar to keybr but focused on N-gram sequences rather than individual letters. Generates exercises from bigram/trigram frequency tables with customizable performance requirements.

**Source:** https://ranelpadon.github.io/ngram-type/, https://github.com/ranelpadon/ngram-type

### 3.6 Comparison Matrix

| Feature | Keybr | Monkeytype | TypeRacer | TypingClub | Amphetype | Ngram Type |
|---------|-------|------------|-----------|------------|-----------|------------|
| Per-key speed | Yes | No | No | Yes | Yes | No |
| Bigram analysis | No (implicit) | No | No | No | Yes | Yes |
| Adaptive lessons | Yes | No | No | Yes | No | Yes |
| Weakness focusing | Yes | No | No | Partial | Analysis only | Yes |
| Accuracy tracking | Yes | Yes | Yes | Yes | Yes | Yes |
| Learning rate | Yes | No | No | No | No | No |
| Confidence scoring | Yes | No | No | No | No | No |
| Multiplayer | Yes | No | Yes | No | No | No |
| Open source | Yes | Yes | No | No | Yes | Yes |
| Real text | Optional | Yes | Yes | Yes | Yes | No |

---

## 4. Academic and Community Knowledge on Typing Improvement

### 4.1 Deliberate Practice Research

**Key paper:** "A Deliberate Practice Account of Typing Proficiency in Everyday Typists" (Keith & Ericsson, 2007, published in _Journal of Experimental Psychology: Applied_)

Core findings:
- The most determining factor for typing performance was **deliberate practice** -- specifically, training with the explicit goal of typing fast
- Participants who had attended a typing class AND adopted speed goals during everyday typing achieved the highest performance
- More proficient typists reported: more years of practice, more daily typing time, less handwritten note-taking, more fingers used, fewer looks at the keyboard
- **Even after years of experience**, engagement in everyday typing can serve as an opportunity for further skill improvement IF individuals push themselves intentionally

**Source:** https://pubmed.ncbi.nlm.nih.gov/17924799/, https://psycnet.apa.org/record/2007-14487-003

### 4.2 Typing Expertise Study (Large Population)

**Paper:** "Typing expertise in a large student population" (Cognitive Research: Principles and Implications, 2022)

Key findings:
- Performance is significantly impacted by text length, typing accuracy, and word frequency
- These three factors should be primary targets for improvement
- Typing speed follows a log-normal distribution in the general population
- Self-taught typists can achieve speeds comparable to formally trained typists, but with less consistent finger assignments

**Source:** https://link.springer.com/article/10.1186/s41235-022-00424-3

### 4.3 Keystroke Dynamics Research

Keystroke dynamics -- the fine-grained timing patterns of typing -- contain rich information:
- **Dwell time** (key held duration) and **flight time** (time between key release and next key press) form unique biometric signatures
- Patterns can predict gender, native language, and dominant hand
- Keystroke timing reflects cognitive complexity of the task being performed
- These same timing features are exactly what enables per-key and per-bigram typing analysis

**Source:** https://dl.acm.org/doi/abs/10.1016/j.ijhcs.2015.04.005, https://www.researchgate.net/publication/277026898

### 4.4 Common Bottlenecks (Community Knowledge)

Based on extensive discussion in the Colemak forum, r/typing, and keyboard layout research:

#### Weak Fingers
- **Pinky and ring finger** are universally the weakest and slowest
- Pinky-ring same-hand bigrams are particularly problematic
- Many self-taught typists rely on 6-7 fingers, letting the dominant hand carry most load
- This creates a speed ceiling that requires conscious retraining to break

#### Same-Finger Bigrams (SFBs)
- **The single biggest physical bottleneck in typing**
- Successive keys typed with the same finger require that finger to travel to a new position before striking again
- Target: <2% of all bigrams should be same-finger
- QWERTY has notably bad SFBs: "ed", "de", "un", "nu", "my", "ec", "ce"
- Alternative layouts (Colemak, Dvorak) specifically optimize to minimize SFBs

#### Hand Alternation
- Alternating hands between keystrokes is faster than same-hand sequences
- The ideal is high hand alternation with minimal same-finger usage
- "Rolls" (same-hand sequences moving in one direction, inward or outward) are faster than "redirects" (same-hand sequences that change direction)

#### Common Problematic Bigrams on QWERTY
- Same-finger: "ed", "de", "un", "nu", "my", "ec", "ce", "br", "rb"
- Pinky stretches: "qa", "az", "pl", ";p"
- Awkward reaches: "b" (index finger stretch), "y" (index finger stretch)

### 4.5 Best Practices for Training

Community consensus on effective improvement strategies:

1. **Accuracy-first approach**: Slow down to achieve 95%+ accuracy. Speed naturally increases as muscle memory solidifies.
2. **Targeted weakness drilling**: Practice your worst keys/bigrams specifically, not random text.
3. **Progressive complexity**: Start with a small character set and expand (exactly keybr's approach).
4. **Consistent daily practice**: 15-30 minutes daily beats 2 hours weekly.
5. **Avoid bad habits**: Looking at keyboard, inconsistent finger assignments, ignoring errors.
6. **Track per-key metrics**: Overall WPM improvement is too coarse. Per-key data reveals exactly where to focus.

**Source:** https://dreymar.colemak.org/training.html, https://forum.colemak.com/topic/2201-training-with-amphetype/

---

## 5. What a Keylogger Needs to Capture for Keybr-Style Analysis

### 5.1 Minimum Data per Keystroke

To replicate keybr's analysis, each keystroke event must capture:

```
{
  "event_type": "keydown" | "keyup",
  "timestamp_ms": 1711612800000.123,  // high-resolution timestamp
  "key_code": "KeyA",                 // physical key identifier
  "character": "a",                   // produced character (after modifiers)
  "modifiers": {
    "shift": false,
    "ctrl": false,
    "alt": false,
    "meta": false
  }
}
```

### 5.2 Derived Metrics (Computed from Raw Data)

From the raw keystroke stream, these metrics can be derived:

#### Per-Keystroke Derived Data
| Derived Metric | Calculation | Keybr Equivalent |
|---------------|-------------|-------------------|
| **Inter-key interval (IKI)** | `timestamp[n] - timestamp[n-1]` | `timeToType` in Step |
| **Dwell time** | `keyup_timestamp - keydown_timestamp` | Not tracked by keybr |
| **Flight time** | `keydown[n] - keyup[n-1]` | Not tracked by keybr |
| **Is error** | Character doesn't match expected sequence | `typo` in Step |
| **Is backspace** | `key_code === "Backspace"` | `clearChar` input type |

#### Per-Key Aggregate Data
| Derived Metric | Calculation | Keybr Equivalent |
|---------------|-------------|-------------------|
| **Mean time-to-type** | Average IKI for correct hits of character X | `timeToType` in Histogram Sample |
| **Hit count** | Number of correct typings of character X | `hitCount` |
| **Miss count** | Number of errors on character X | `missCount` |
| **EMA-filtered speed** | Exponential moving average (alpha=0.1) of per-session mean | `filteredTimeToType` |
| **Best filtered speed** | Minimum of all EMA values | `bestTimeToType` |
| **Confidence** | `targetTimeToType / currentEMA` | `confidence` in LessonKey |

#### Per-Bigram Aggregate Data (BEYOND keybr)
| Derived Metric | Calculation |
|---------------|-------------|
| **Bigram time** | IKI between character pairs (e.g., time from 't' to 'h') |
| **Same-finger bigram detection** | Map keys to fingers, flag consecutive same-finger usage |
| **Hand alternation detection** | Map keys to hands, flag alternation vs. same-hand |
| **Bigram error rate** | Error frequency for specific character pairs |

#### Per-Session Aggregate Data
| Derived Metric | Calculation | Keybr Equivalent |
|---------------|-------------|-------------------|
| **WPM** | `(chars / (time_ms/1000)) * 60 / 5` | `speed` (in CPM) |
| **Accuracy** | `(total - errors) / total` | `accuracy` |
| **Score** | `(speed * complexity) / (errors + 1) * (length / 50)` | `score` |
| **Complexity** | Number of distinct characters | `histogram.complexity` |

### 5.3 Critical Implementation Details

#### Timestamp Resolution
- Keybr uses JavaScript `performance.now()` or `Date.now()` with millisecond resolution
- For a keylogger, **microsecond resolution is ideal** but millisecond is sufficient
- Linux: `clock_gettime(CLOCK_MONOTONIC)` gives nanosecond resolution
- The jitter in USB HID polling (typically 1ms) is the practical limit anyway

#### What Keybr Does NOT Track (But a Keylogger Could)

A system-level keylogger has access to information keybr cannot capture because it runs in a browser:

1. **Key press vs. key release timing (dwell time)** -- keybr only gets `keydown` events with inter-key intervals. A keylogger can capture both press and release for dwell time analysis.

2. **Cross-application typing** -- keybr only sees typing in its own interface. A keylogger sees all typing everywhere -- real-world typing patterns in emails, code editors, chat.

3. **Modifier key timing** -- How long Shift is held, timing of Ctrl+key combos, etc.

4. **Physical key identification** -- keybr maps to characters. A keylogger can capture raw scancodes, allowing analysis independent of keyboard layout.

5. **Typing context** -- What application is active, whether the user is composing vs. copying, coding vs. chatting.

#### Session Detection

Keybr detects practice sessions by looking for gaps > 1 hour between samples, or points where performance starts declining. For a keylogger analyzing real-world typing:

- Define sessions by inactivity gaps (e.g., no keystrokes for 5+ minutes)
- Track active application to segment by context
- Minimum session length threshold (e.g., 30+ characters) to filter noise

#### Error Detection Without Expected Text

Keybr knows what the user should type (it generated the text). A real-world keylogger does not. Error detection approaches:

1. **Backspace frequency** -- Each backspace implies an error correction. Count backspace sequences and map to the characters deleted.
2. **Backspace-retype patterns** -- If user types "teh" then backspaces 2x and types "he", you know "eh" was an error and "he" was intended.
3. **Statistical anomalies** -- Unusually long pauses followed by character sequences suggest hesitation/correction.
4. **Known typo patterns** -- Common transpositions ("teh" -> "the") can be detected heuristically.

### 5.4 Minimum Viable Data Schema

For a keylogger that replicates keybr-level analysis:

```python
@dataclass
class KeyEvent:
    timestamp: float        # high-resolution timestamp (ms)
    event_type: str         # "press" or "release"
    key_code: str           # physical key identifier (e.g., "KEY_A")
    character: str | None   # produced character, if printable
    modifiers: int          # bitmask: shift=1, ctrl=2, alt=4, meta=8
    application: str | None # active window/application name

@dataclass
class TypingSession:
    start_time: float
    end_time: float
    events: list[KeyEvent]
    application: str | None

@dataclass
class KeyMetrics:
    character: str
    hit_count: int
    miss_count: int           # estimated from backspace patterns
    mean_iki: float           # mean inter-key interval in ms
    ema_iki: float            # exponential moving average (alpha=0.1)
    best_ema_iki: float       # best EMA ever
    mean_dwell: float         # mean key hold duration
    confidence: float         # target_iki / ema_iki

@dataclass
class BigramMetrics:
    bigram: str               # e.g., "th"
    count: int
    mean_transition_time: float
    same_finger: bool
    same_hand: bool
    finger_pair: tuple[str, str]  # e.g., ("left_index", "left_middle")
```

### 5.5 Replicating Keybr's Key Features

To build a keybr-equivalent adaptive system from keylogger data:

| Keybr Feature | Keylogger Implementation |
|--------------|--------------------------|
| Per-key confidence scoring | Compute EMA of per-key IKI, calculate confidence as target/actual ratio |
| Weakness identification | Sort keys by confidence, lowest = weakest |
| Progressive key introduction | Not applicable for real-world keylogging (user types all keys). Instead, prioritize practice recommendations. |
| Learning rate estimation | Polynomial regression on per-key EMA values over time |
| Focused word generation | Generate practice text emphasizing weakest keys/bigrams |
| Accuracy streaks | Track consecutive sessions above accuracy thresholds |
| Score calculation | `(cpm * distinct_chars) / (errors + 1) * (chars / 50)` |

### 5.6 Beyond Keybr -- Advanced Analysis Possible with a Keylogger

1. **Real-world vs. practice performance gap** -- Compare typing metrics during practice sessions vs. natural typing
2. **Application-specific profiles** -- Different typing patterns in code editors vs. chat vs. email
3. **Fatigue detection** -- Speed/accuracy degradation over long typing sessions
4. **Time-of-day patterns** -- When the user types best
5. **Bigram/trigram heat maps** -- Visual representation of which key transitions are slow
6. **Finger workload distribution** -- Map all keystrokes to fingers, identify overloaded/underused fingers
7. **Posture/habit inference** -- Consistent patterns in modifier usage, key holds, etc.

---

## Sources

### Primary Sources (Source Code)
- [keybr.com GitHub Repository](https://github.com/aradzie/keybr.com) -- Full source code, MIT license
  - `packages/keybr-lesson/lib/guided.ts` -- Core adaptive algorithm
  - `packages/keybr-lesson/lib/key.ts` -- LessonKey confidence model
  - `packages/keybr-lesson/lib/target.ts` -- Target speed and confidence calculation
  - `packages/keybr-lesson/lib/learningrate.ts` -- Polynomial regression learning rate
  - `packages/keybr-lesson/lib/learningsession.ts` -- Session boundary detection
  - `packages/keybr-lesson/lib/settings.ts` -- All configurable parameters
  - `packages/keybr-textinput/lib/textinput.ts` -- Keystroke processing and error recovery
  - `packages/keybr-textinput/lib/histogram.ts` -- Per-character aggregation
  - `packages/keybr-textinput/lib/stats.ts` -- Per-lesson statistics
  - `packages/keybr-result/lib/result.ts` -- Result model with speed/accuracy/score
  - `packages/keybr-result/lib/keystats.ts` -- Per-key EMA tracking
  - `packages/keybr-result/lib/summarystats.ts` -- Aggregate statistics
  - `packages/keybr-result/lib/accuracy.ts` -- Accuracy streak tracking
  - `packages/keybr-phonetic-model/lib/phoneticmodel.ts` -- Markov chain word generation
  - `packages/keybr-phonetic-model/lib/filter.ts` -- Letter filtering for word generation
  - `packages/keybr-math/lib/filter.ts` -- Exponential moving average implementation

### Web Sources
- [Keybr Review 2026 -- CosmicKeys](https://cosmickeys.app/en/blog/keybr-review)
- [Keybr.com Help Page](https://www.keybr.com/help)
- [Keybr Beginner's Guide -- TypingDoneWell](https://typingdonewell.com/blog/how-to-use-keybr-beginners-guide-with-photos/)
- [Monkeytype Statistics and Analytics](https://monkey-types.com/does-monkeytype-provide-typing-statistics-and-analytics/)
- [TypeRacer Points and Competitions](https://blog.typeracer.com/2017/07/26/introducing-points-and-competitions/)
- [TypeRacer Data](https://typeracerdata.com/)
- [TypingClub](https://www.typingclub.com/)
- [Ngram Type](https://ranelpadon.github.io/ngram-type/)
- [DreymaR's Big Bag -- Typing Training](https://dreymar.colemak.org/training.html)
- [Amphetype Training Discussion -- Colemak Forum](https://forum.colemak.com/topic/2201-training-with-amphetype/)
- [Same-Finger Bigram Modeling -- Colemak Forum](https://forum.colemak.com/topic/2354-modelling-of-pinkyringerfinger-bigrams/)
- [Bigram Blitz -- TypingTest.com](https://www.typingtest.com/bigram-blitz/)
- [Typing Muscle Memory -- TypeTest.io](https://typetest.io/blog/posts/2026-01-29-typing-muscle-memory-train-your-fingers.html)

### Academic Sources
- Keith, N., & Ericsson, K. A. (2007). "A deliberate practice account of typing proficiency in everyday typists." _Journal of Experimental Psychology: Applied_, 13(3), 135-145. [PubMed](https://pubmed.ncbi.nlm.nih.gov/17924799/) | [APA PsycNet](https://psycnet.apa.org/record/2007-14487-003)
- Pinet, S., et al. (2022). "Typing expertise in a large student population." _Cognitive Research: Principles and Implications_, 7, 24. [Springer](https://link.springer.com/article/10.1186/s41235-022-00424-3)
- Locklear, H., et al. (2015). "Utilizing linguistically enhanced keystroke dynamics to predict typist cognition and demographics." _International Journal of Human-Computer Studies_, 82, 60-68. [ACM DL](https://dl.acm.org/doi/abs/10.1016/j.ijhcs.2015.04.005)
- "Analysis and Predictions of Factors on Typing Efficiency." _IJHSR_, Vol. 6, Issue 3. [PDF](https://terra-docs.s3.us-east-2.amazonaws.com/IJHSR/Articles/volume6-issue3/IJHSR_2024_63_53.pdf)
- [Keystroke Logging -- Wikipedia](https://en.wikipedia.org/wiki/Keystroke_logging)
