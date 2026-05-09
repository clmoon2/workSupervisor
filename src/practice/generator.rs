use rand::prelude::*;
use rand_chacha::ChaCha8Rng;
use std::collections::HashSet;

const WORD_LIST: &[&str] = &[
    "the", "be", "to", "of", "and", "a", "in", "that", "have", "it",
    "for", "not", "on", "with", "he", "as", "you", "do", "at", "this",
    "but", "his", "by", "from", "they", "we", "say", "her", "she", "or",
    "an", "will", "my", "one", "all", "would", "there", "their", "what",
    "so", "up", "out", "if", "about", "who", "get", "which", "go", "me",
    "when", "make", "can", "like", "time", "no", "just", "him", "know",
    "take", "people", "into", "year", "your", "good", "some", "could",
    "them", "see", "other", "than", "then", "now", "look", "only", "come",
    "its", "over", "think", "also", "back", "after", "use", "two", "how",
    "our", "work", "first", "well", "way", "even", "new", "want", "because",
    "any", "these", "give", "day", "most", "us", "great", "between", "need",
    "large", "under", "never", "each", "much", "begin", "those", "both",
    "life", "being", "many", "family", "own", "still", "high", "last",
    "long", "story", "small", "another", "found", "live", "where", "around",
    "every", "world", "next", "below", "keep", "point", "system", "set",
    "place", "while", "help", "hand", "enough", "home", "right", "old",
    "number", "school", "through", "very", "night", "part", "change", "move",
    "left", "house", "group", "state", "turn", "start", "might", "run",
    "against", "always", "press", "close", "power", "open", "question",
    "possible", "head", "learn", "develop", "study", "book", "young",
    "important", "until", "form", "word", "program", "problem", "however",
    "follow", "play", "interest", "present", "building", "company", "water",
    "room", "different", "write", "try", "provide", "service", "plan", "eye",
    "together", "city", "business", "side", "member", "hold", "game", "often",
    "real", "seem", "mind", "human", "end", "war", "within", "line", "second",
    "name", "example", "among", "bring", "short", "best", "sure", "during",
    "tell", "boy", "body", "face", "since", "area", "market", "thing",
    "stand", "already", "money", "fact", "child", "result", "level", "effect",
    "field", "kind", "cut", "produce", "away", "return", "able", "student",
    "job", "issue", "order", "control", "ground", "social", "light",
    "history", "simple", "special", "major", "free", "strong", "political",
    "reason", "early", "center", "force", "idea", "along", "action",
    "national", "period", "course", "local", "hard", "offer", "thought",
    "today", "person", "common", "full", "car", "low", "quality", "quite",
    "pay", "river", "continue", "six", "meet", "figure", "type", "value",
    "base", "several", "size", "report", "role", "model", "fund", "land",
    "age", "catch", "bit", "modern", "record", "table", "voice", "picture",
    "door", "public", "bad", "across", "ready", "reach", "event", "break",
    "drive", "accept", "black", "music", "spend", "appear", "tax", "happen",
    "film", "morning", "walk", "require", "single", "thousand", "practice",
    "month", "quarter", "material", "project", "expect", "standard",
    "available", "quick", "view", "window", "paper", "above", "pull", "box",
    "explain", "mix", "fix", "join", "pick", "zero", "jump", "buzz",
    "quiz", "jinx", "pixel", "proxy", "relax", "complex", "oxygen",
    "zigzag", "jacket", "freeze", "squeeze", "plaque", "unique", "acquire",
    "anxiety", "magazine", "maximize", "organize", "recognize", "jockey",
    "kayak", "plaza", "gazette", "grizzly", "puzzle", "fizz", "fuzz",
    "jazz", "hazard", "wizard", "lizard", "blizzard", "drizzle",
    "frizzle", "guzzle", "muzzle", "nozzle", "exit", "extra", "exact",
    "exceed", "excite", "exclude", "excuse", "execute", "exempt", "exhaust",
    "exhibit", "expand", "expense", "explode", "export",
    "expose", "express", "extend", "extreme", "twelve", "twenty", "swift",
    "switch", "symbol", "syntax", "thread", "phrase", "script",
    "knight", "wreck", "rhythm", "python", "flux", "crux", "apex",
];

const VOWELS: &[char] = &['a', 'e', 'i', 'o', 'u'];
const CONSONANTS: &[char] = &['b','c','d','f','g','h','j','k','l','m','n','p','q','r','s','t','v','w','x','y','z'];

fn score_word(word: &str, weak_keys: &HashSet<char>, weak_bigrams: &HashSet<(char, char)>) -> f64 {
    let mut score = 0.0f64;
    let chars: Vec<char> = word.chars().collect();
    for &ch in &chars {
        if weak_keys.contains(&ch) { score += 2.0; }
    }
    for i in 0..chars.len().saturating_sub(1) {
        if weak_bigrams.contains(&(chars[i], chars[i + 1])) { score += 3.0; }
    }
    score += word.len() as f64 * 0.1;
    score
}

pub fn generate_practice_text(weak_keys: Option<&[String]>, weak_bigrams: Option<&[(String, String)]>, word_count: usize, seed: Option<u64>) -> String {
    let mut rng = match seed {
        Some(s) => ChaCha8Rng::seed_from_u64(s),
        None => ChaCha8Rng::from_entropy(),
    };

    let wk: HashSet<char> = weak_keys.map(|ks| ks.iter().filter_map(|k| k.chars().next()).collect()).unwrap_or_default();
    let wb: HashSet<(char, char)> = weak_bigrams.map(|bs| bs.iter().filter_map(|(a, b)| {
        Some((a.chars().next()?, b.chars().next()?))
    }).collect()).unwrap_or_default();

    if wk.is_empty() && wb.is_empty() {
        let words: Vec<&str> = (0..word_count).map(|_| WORD_LIST[rng.gen_range(0..WORD_LIST.len())]).collect();
        return words.join(" ");
    }

    let scored: Vec<(&str, f64)> = WORD_LIST.iter().map(|w| (*w, score_word(w, &wk, &wb))).collect();
    let targeted: Vec<(&str, f64)> = scored.iter().filter(|(_, s)| *s > 1.0).cloned().collect();
    let filler: Vec<&str> = scored.iter().filter(|(_, s)| *s <= 1.0).map(|(w, _)| *w).collect();

    if targeted.is_empty() {
        let words: Vec<&str> = (0..word_count).map(|_| WORD_LIST[rng.gen_range(0..WORD_LIST.len())]).collect();
        return words.join(" ");
    }

    let target_count = (word_count as f64 * 0.7) as usize;
    let filler_count = word_count - target_count;

    let weights: Vec<f64> = targeted.iter().map(|(_, s)| *s).collect();
    let total_weight: f64 = weights.iter().sum();

    let mut all_words: Vec<&str> = Vec::new();
    for _ in 0..target_count {
        let mut r = rng.gen_range(0.0..total_weight);
        let mut chosen = targeted[0].0;
        for (w, wt) in &targeted {
            r -= wt;
            if r <= 0.0 { chosen = w; break; }
        }
        all_words.push(chosen);
    }
    if !filler.is_empty() {
        for _ in 0..filler_count {
            all_words.push(filler[rng.gen_range(0..filler.len())]);
        }
    }
    all_words.shuffle(&mut rng);
    all_words.join(" ")
}

pub fn generate_drill_text(target_keys: &[String], length: usize, seed: Option<u64>) -> String {
    let mut rng = match seed {
        Some(s) => ChaCha8Rng::seed_from_u64(s),
        None => ChaCha8Rng::from_entropy(),
    };

    let vowel_set: HashSet<char> = VOWELS.iter().copied().collect();
    let target_vowels: Vec<char> = target_keys.iter()
        .filter_map(|k| k.chars().next())
        .filter(|c| vowel_set.contains(c))
        .collect();
    let target_consonants: Vec<char> = target_keys.iter()
        .filter_map(|k| k.chars().next())
        .filter(|c| !vowel_set.contains(c))
        .collect();

    let tv = if target_vowels.is_empty() { vec!['a', 'e'] } else { target_vowels };
    let tc = if target_consonants.is_empty() { vec!['t', 'n'] } else { target_consonants };

    let mut words = Vec::new();
    for _ in 0..length {
        let wlen = rng.gen_range(3..=7);
        let mut word = String::new();
        let mut use_consonant = rng.gen_range(0.0..1.0) > 0.3;

        for _ in 0..wlen {
            let ch = if use_consonant {
                if rng.gen_range(0.0..1.0) < 0.7 { tc[rng.gen_range(0..tc.len())] }
                else { CONSONANTS[rng.gen_range(0..CONSONANTS.len())] }
            } else {
                if rng.gen_range(0.0..1.0) < 0.6 { tv[rng.gen_range(0..tv.len())] }
                else { VOWELS[rng.gen_range(0..VOWELS.len())] }
            };
            word.push(ch);
            use_consonant = !use_consonant;
        }
        words.push(word);
    }
    words.join(" ")
}

pub fn word_list_len() -> usize {
    WORD_LIST.len()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_general_practice() {
        let text = generate_practice_text(None, None, 20, Some(42));
        assert_eq!(text.split_whitespace().count(), 20);
    }

    #[test]
    fn test_targeted_practice() {
        let weak = vec!["z".into(), "x".into(), "q".into()];
        let text = generate_practice_text(Some(&weak), None, 30, Some(42));
        assert_eq!(text.split_whitespace().count(), 30);
        let target_count = text.chars().filter(|c| "zxq".contains(*c)).count();
        assert!(target_count > 0);
    }

    #[test]
    fn test_with_bigrams() {
        let weak = vec!["z".into()];
        let bgs = vec![("t".into(), "h".into()), ("q".into(), "u".into())];
        let text = generate_practice_text(Some(&weak), Some(&bgs), 30, Some(42));
        assert_eq!(text.split_whitespace().count(), 30);
    }

    #[test]
    fn test_deterministic() {
        let t1 = generate_practice_text(None, None, 20, Some(99));
        let t2 = generate_practice_text(None, None, 20, Some(99));
        assert_eq!(t1, t2);
    }

    #[test]
    fn test_different_seeds() {
        let t1 = generate_practice_text(None, None, 20, Some(1));
        let t2 = generate_practice_text(None, None, 20, Some(2));
        assert_ne!(t1, t2);
    }

    #[test]
    fn test_no_empty_words() {
        let text = generate_practice_text(None, None, 50, Some(42));
        for word in text.split_whitespace() {
            assert!(!word.is_empty());
        }
    }

    #[test]
    fn test_word_list_not_empty() {
        assert!(word_list_len() > 100);
    }

    #[test]
    fn test_drill_basic() {
        let text = generate_drill_text(&["z".into(), "x".into()], 10, Some(42));
        assert_eq!(text.split_whitespace().count(), 10);
    }

    #[test]
    fn test_drill_targets_weak() {
        let text = generate_drill_text(&["z".into()], 20, Some(42));
        let z_count = text.chars().filter(|c| *c == 'z').count();
        assert!(z_count > 5);
    }

    #[test]
    fn test_drill_pronounceable() {
        let text = generate_drill_text(&["t".into(), "n".into(), "s".into()], 10, Some(42));
        for word in text.split_whitespace() {
            assert!(word.chars().any(|c| "aeiou".contains(c)), "'{}' has no vowels", word);
        }
    }

    #[test]
    fn test_drill_word_length() {
        let text = generate_drill_text(&["p".into(), "l".into()], 30, Some(42));
        for word in text.split_whitespace() {
            assert!(word.len() >= 3 && word.len() <= 7, "word '{}' len {} out of range", word, word.len());
        }
    }

    #[test]
    fn test_drill_deterministic() {
        let t1 = generate_drill_text(&["q".into()], 10, Some(55));
        let t2 = generate_drill_text(&["q".into()], 10, Some(55));
        assert_eq!(t1, t2);
    }
}
