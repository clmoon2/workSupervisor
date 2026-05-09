use std::collections::HashMap;
use std::sync::LazyLock;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
#[repr(u8)]
pub enum Finger {
    LPinky = 0,
    LRing = 1,
    LMiddle = 2,
    LIndex = 3,
    RIndex = 4,
    RMiddle = 5,
    RRing = 6,
    RPinky = 7,
    Thumb = 8,
}

impl Finger {
    pub fn name(&self) -> &'static str {
        match self {
            Finger::LPinky => "L.Pinky",
            Finger::LRing => "L.Ring",
            Finger::LMiddle => "L.Mid",
            Finger::LIndex => "L.Index",
            Finger::RIndex => "R.Index",
            Finger::RMiddle => "R.Mid",
            Finger::RRing => "R.Ring",
            Finger::RPinky => "R.Pinky",
            Finger::Thumb => "Thumb",
        }
    }

    pub fn all() -> &'static [Finger] {
        &[
            Finger::LPinky, Finger::LRing, Finger::LMiddle, Finger::LIndex,
            Finger::RIndex, Finger::RMiddle, Finger::RRing, Finger::RPinky,
            Finger::Thumb,
        ]
    }
}

pub static FINGER_MAP: LazyLock<HashMap<&'static str, Finger>> = LazyLock::new(|| {
    let mut m = HashMap::new();
    // Left pinky
    for k in ["`", "1", "q", "a", "z"] { m.insert(k, Finger::LPinky); }
    // Left ring
    for k in ["2", "w", "s", "x"] { m.insert(k, Finger::LRing); }
    // Left middle
    for k in ["3", "e", "d", "c"] { m.insert(k, Finger::LMiddle); }
    // Left index
    for k in ["4", "5", "r", "t", "f", "g", "v", "b"] { m.insert(k, Finger::LIndex); }
    // Right index
    for k in ["6", "7", "y", "u", "h", "j", "n", "m"] { m.insert(k, Finger::RIndex); }
    // Right middle
    for k in ["8", "i", "k", ","] { m.insert(k, Finger::RMiddle); }
    // Right ring
    for k in ["9", "o", "l", "."] { m.insert(k, Finger::RRing); }
    // Right pinky
    for k in ["0", "-", "=", "p", "[", "]", "\\", ";", "'", "/", "backspace", "enter"] {
        m.insert(k, Finger::RPinky);
    }
    // Thumb
    m.insert("space", Finger::Thumb);
    m
});

pub fn get_finger(key: &str) -> Option<Finger> {
    FINGER_MAP.get(key).copied()
}

pub fn get_hand(key: &str) -> Option<&'static str> {
    get_finger(key).map(|f| match f {
        Finger::Thumb => "thumb",
        f if (f as u8) <= Finger::LIndex as u8 => "left",
        _ => "right",
    })
}

pub fn is_same_finger(a: &str, b: &str) -> bool {
    match (get_finger(a), get_finger(b)) {
        (Some(fa), Some(fb)) => fa == fb,
        _ => false,
    }
}

pub fn is_same_hand(a: &str, b: &str) -> bool {
    match (get_hand(a), get_hand(b)) {
        (Some(ha), Some(hb)) => ha == hb,
        _ => false,
    }
}

#[derive(Debug, Clone)]
pub struct FingerStats {
    pub finger: Finger,
    pub name: String,
    pub total_presses: i64,
    pub load_pct: f64,
    pub avg_latency_ms: f64,
    pub error_rate: f64,
}

pub struct KeyMetricInput {
    pub key: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub error_rate: f64,
}

pub fn compute_finger_stats(key_metrics: &[KeyMetricInput], total_presses: i64) -> Vec<FingerStats> {
    let mut finger_data: HashMap<Finger, (i64, f64, f64)> = HashMap::new(); // (count, weighted_lat, weighted_err)

    for km in key_metrics {
        if let Some(finger) = get_finger(&km.key) {
            let entry = finger_data.entry(finger).or_insert((0, 0.0, 0.0));
            entry.0 += km.count;
            entry.1 += km.avg_latency_ms * km.count as f64;
            entry.2 += km.error_rate * km.count as f64;
        }
    }

    let mut results: Vec<FingerStats> = finger_data
        .into_iter()
        .filter(|(_, (count, _, _))| *count > 0)
        .map(|(finger, (count, wlat, werr))| FingerStats {
            finger,
            name: finger.name().to_string(),
            total_presses: count,
            load_pct: if total_presses > 0 { count as f64 / total_presses as f64 * 100.0 } else { 0.0 },
            avg_latency_ms: wlat / count as f64,
            error_rate: werr / count as f64,
        })
        .collect();

    results.sort_by_key(|f| f.finger as u8);
    results
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_home_row_left() {
        assert_eq!(get_finger("a"), Some(Finger::LPinky));
        assert_eq!(get_finger("s"), Some(Finger::LRing));
        assert_eq!(get_finger("d"), Some(Finger::LMiddle));
        assert_eq!(get_finger("f"), Some(Finger::LIndex));
    }

    #[test]
    fn test_home_row_right() {
        assert_eq!(get_finger("j"), Some(Finger::RIndex));
        assert_eq!(get_finger("k"), Some(Finger::RMiddle));
        assert_eq!(get_finger("l"), Some(Finger::RRing));
        assert_eq!(get_finger(";"), Some(Finger::RPinky));
    }

    #[test]
    fn test_all_letters_mapped() {
        for c in b'a'..=b'z' {
            let s = String::from(c as char);
            assert!(get_finger(&s).is_some(), "'{}' not in FINGER_MAP", s);
        }
    }

    #[test]
    fn test_numbers_mapped() {
        for c in b'0'..=b'9' {
            let s = String::from(c as char);
            assert!(get_finger(&s).is_some(), "'{}' not in FINGER_MAP", s);
        }
    }

    #[test]
    fn test_space_is_thumb() {
        assert_eq!(get_finger("space"), Some(Finger::Thumb));
    }

    #[test]
    fn test_unknown_key() {
        assert_eq!(get_finger("f13"), None);
        assert_eq!(get_finger("unknown"), None);
    }

    #[test]
    fn test_left_hand() {
        for key in ["q", "w", "e", "r", "t", "a", "s", "d", "f", "g", "z", "x", "c", "v", "b"] {
            assert_eq!(get_hand(key), Some("left"), "'{}' should be left hand", key);
        }
    }

    #[test]
    fn test_right_hand() {
        for key in ["y", "u", "i", "o", "p", "h", "j", "k", "l", "n", "m"] {
            assert_eq!(get_hand(key), Some("right"), "'{}' should be right hand", key);
        }
    }

    #[test]
    fn test_thumb() {
        assert_eq!(get_hand("space"), Some("thumb"));
    }

    #[test]
    fn test_unknown_hand() {
        assert_eq!(get_hand("unknown"), None);
    }

    #[test]
    fn test_same_finger() {
        assert!(is_same_finger("e", "d")); // both left middle
        assert!(is_same_finger("e", "c")); // both left middle
    }

    #[test]
    fn test_different_finger_same_hand() {
        assert!(!is_same_finger("a", "s"));
        assert!(is_same_hand("a", "s"));
    }

    #[test]
    fn test_different_hand() {
        assert!(!is_same_finger("a", "j"));
        assert!(!is_same_hand("a", "j"));
    }

    #[test]
    fn test_unknown_key_same() {
        assert!(!is_same_finger("a", "unknown"));
        assert!(!is_same_hand("a", "unknown"));
    }

    #[test]
    fn test_all_fingers_named() {
        for finger in Finger::all() {
            assert!(!finger.name().is_empty());
        }
    }

    #[test]
    fn test_compute_finger_stats_empty() {
        assert!(compute_finger_stats(&[], 0).is_empty());
    }

    #[test]
    fn test_compute_finger_stats_basic() {
        let km = vec![
            KeyMetricInput { key: "a".into(), count: 50, avg_latency_ms: 120.0, error_rate: 0.02 },
            KeyMetricInput { key: "s".into(), count: 40, avg_latency_ms: 110.0, error_rate: 0.01 },
            KeyMetricInput { key: "j".into(), count: 45, avg_latency_ms: 100.0, error_rate: 0.03 },
        ];
        let result = compute_finger_stats(&km, 135);
        assert!(!result.is_empty());
        let total_load: f64 = result.iter().map(|f| f.load_pct).sum();
        assert!((total_load - 100.0).abs() < 0.1);
    }

    #[test]
    fn test_compute_finger_stats_single_finger() {
        let km = vec![
            KeyMetricInput { key: "a".into(), count: 100, avg_latency_ms: 120.0, error_rate: 0.0 },
            KeyMetricInput { key: "q".into(), count: 50, avg_latency_ms: 150.0, error_rate: 0.0 },
        ];
        let result = compute_finger_stats(&km, 150);
        assert_eq!(result.len(), 1);
        assert_eq!(result[0].finger, Finger::LPinky);
        assert!((result[0].load_pct - 100.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_finger_stats_unknown_skipped() {
        let km = vec![
            KeyMetricInput { key: "unknown_key".into(), count: 50, avg_latency_ms: 120.0, error_rate: 0.0 },
        ];
        assert!(compute_finger_stats(&km, 50).is_empty());
    }
}
