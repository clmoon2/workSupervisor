use std::collections::{HashMap, HashSet};
use std::sync::LazyLock;

use crate::capture::events::MODIFIER_KEYS;
use crate::storage::database::Database;

pub const MAX_GAP_MS: f64 = 2000.0;
pub const MIN_GAP_MS: f64 = 10.0;

pub static SKIP_KEYS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    let mut s: HashSet<&str> = MODIFIER_KEYS.iter().copied().collect();
    for k in ["escape", "tab", "up", "down", "left", "right",
              "home", "end", "page_up", "page_down", "insert", "delete"] {
        s.insert(k);
    }
    for i in 1..=12 {
        s.insert(match i {
            1 => "f1", 2 => "f2", 3 => "f3", 4 => "f4",
            5 => "f5", 6 => "f6", 7 => "f7", 8 => "f8",
            9 => "f9", 10 => "f10", 11 => "f11", 12 => "f12",
            _ => unreachable!(),
        });
    }
    s
});

#[derive(Debug, Clone)]
pub struct KeyMetrics {
    pub key: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub median_latency_ms: f64,
    pub p95_latency_ms: f64,
    pub std_dev_ms: f64,
    pub error_rate: f64,
}

impl KeyMetrics {
    pub fn consistency(&self) -> f64 {
        if self.median_latency_ms == 0.0 { 0.0 } else { self.std_dev_ms / self.median_latency_ms }
    }

    pub fn speed_score(&self) -> f64 {
        if self.median_latency_ms == 0.0 { 0.0 } else { 1000.0 / self.median_latency_ms }
    }

    pub fn overall_score(&self) -> f64 {
        let speed = self.speed_score();
        let accuracy = 1.0 - self.error_rate;
        let consist = (1.0 - self.consistency()).max(0.0);
        speed * accuracy * consist
    }
}

fn median(sorted: &[f64]) -> f64 {
    let n = sorted.len();
    if n == 0 { return 0.0; }
    if n % 2 == 0 { (sorted[n / 2 - 1] + sorted[n / 2]) / 2.0 } else { sorted[n / 2] }
}

fn std_dev(values: &[f64], mean: f64) -> f64 {
    if values.len() < 2 { return 0.0; }
    let variance = values.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (values.len() - 1) as f64;
    variance.sqrt()
}

pub fn compute_key_metrics(db: &Database, session_id: Option<i64>, since_ms: Option<f64>, min_samples: usize) -> Vec<KeyMetrics> {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    if events.is_empty() { return vec![]; }

    let mut key_latencies: HashMap<String, Vec<f64>> = HashMap::new();
    let mut key_errors: HashMap<String, i64> = HashMap::new();
    let mut key_counts: HashMap<String, i64> = HashMap::new();

    let mut prev: Option<&crate::storage::database::KeystrokeRow> = None;
    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) {
            prev = Some(ev);
            continue;
        }
        *key_counts.entry(ev.key.clone()).or_insert(0) += 1;

        if let Some(p) = prev {
            if !SKIP_KEYS.contains(p.key.as_str()) {
                let gap = ev.timestamp_ms - p.timestamp_ms;
                if gap > MIN_GAP_MS && gap < MAX_GAP_MS {
                    key_latencies.entry(ev.key.clone()).or_default().push(gap);
                }
            }
        }

        if ev.key == "backspace" {
            if let Some(p) = prev {
                if !SKIP_KEYS.contains(p.key.as_str()) && p.key != "backspace" {
                    *key_errors.entry(p.key.clone()).or_insert(0) += 1;
                }
            }
        }
        prev = Some(ev);
    }

    let mut results: Vec<KeyMetrics> = Vec::new();
    for (key, count) in &key_counts {
        if key == "backspace" || SKIP_KEYS.contains(key.as_str()) { continue; }
        let latencies = match key_latencies.get(key) {
            Some(l) if l.len() >= min_samples => l,
            _ => continue,
        };

        let mut sorted = latencies.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let p95_idx = ((sorted.len() as f64 * 0.95) as usize).min(sorted.len() - 1);
        let mean = sorted.iter().sum::<f64>() / sorted.len() as f64;

        results.push(KeyMetrics {
            key: key.clone(),
            count: *count,
            avg_latency_ms: mean,
            median_latency_ms: median(&sorted),
            p95_latency_ms: sorted[p95_idx],
            std_dev_ms: std_dev(&sorted, mean),
            error_rate: *key_errors.get(key).unwrap_or(&0) as f64 / *count as f64,
        });
    }

    results.sort_by(|a, b| a.overall_score().partial_cmp(&b.overall_score()).unwrap());
    results
}

pub fn compute_wpm(db: &Database, session_id: Option<i64>, since_ms: Option<f64>) -> f64 {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    if events.len() < 2 { return 0.0; }

    let mut active_time_ms = 0.0;
    let mut char_count = 0i64;
    let mut prev: Option<&crate::storage::database::KeystrokeRow> = None;

    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) { prev = Some(ev); continue; }
        char_count += 1;
        if let Some(p) = prev {
            let gap = ev.timestamp_ms - p.timestamp_ms;
            if gap > MIN_GAP_MS && gap < MAX_GAP_MS {
                active_time_ms += gap;
            }
        }
        prev = Some(ev);
    }

    if active_time_ms == 0.0 { return 0.0; }
    let words = char_count as f64 / 5.0;
    let minutes = active_time_ms / 60_000.0;
    words / minutes
}

pub fn compute_accuracy(db: &Database, session_id: Option<i64>, since_ms: Option<f64>) -> f64 {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    let mut total = 0i64;
    let mut backspaces = 0i64;
    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) { continue; }
        total += 1;
        if ev.key == "backspace" { backspaces += 1; }
    }
    if total == 0 { 100.0 } else { (1.0 - backspaces as f64 / total as f64) * 100.0 }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil;

    #[test]
    fn test_consistency() {
        let m = KeyMetrics { key: "a".into(), count: 100, avg_latency_ms: 150.0, median_latency_ms: 140.0, p95_latency_ms: 250.0, std_dev_ms: 30.0, error_rate: 0.02 };
        assert!((m.consistency() - 30.0 / 140.0).abs() < 1e-6);
    }

    #[test]
    fn test_speed_score() {
        let m = KeyMetrics { key: "a".into(), count: 100, avg_latency_ms: 150.0, median_latency_ms: 100.0, p95_latency_ms: 250.0, std_dev_ms: 30.0, error_rate: 0.0 };
        assert!((m.speed_score() - 10.0).abs() < 1e-6);
    }

    #[test]
    fn test_overall_score_perfect() {
        let m = KeyMetrics { key: "a".into(), count: 100, avg_latency_ms: 100.0, median_latency_ms: 100.0, p95_latency_ms: 100.0, std_dev_ms: 0.0, error_rate: 0.0 };
        assert!((m.overall_score() - 10.0).abs() < 1e-6);
    }

    #[test]
    fn test_overall_score_with_errors() {
        let m = KeyMetrics { key: "a".into(), count: 100, avg_latency_ms: 100.0, median_latency_ms: 100.0, p95_latency_ms: 100.0, std_dev_ms: 0.0, error_rate: 0.5 };
        assert!((m.overall_score() - 5.0).abs() < 1e-6);
    }

    #[test]
    fn test_zero_latency() {
        let m = KeyMetrics { key: "a".into(), count: 100, avg_latency_ms: 0.0, median_latency_ms: 0.0, p95_latency_ms: 0.0, std_dev_ms: 0.0, error_rate: 0.0 };
        assert_eq!(m.consistency(), 0.0);
        assert_eq!(m.speed_score(), 0.0);
        assert_eq!(m.overall_score(), 0.0);
    }

    #[test]
    fn test_empty_db() {
        let (db, _d) = testutil::tmp_db();
        assert!(compute_key_metrics(&db, None, None, 5).is_empty());
    }

    #[test]
    fn test_with_data() {
        let (db, _d) = testutil::populated_db();
        let result = compute_key_metrics(&db, None, None, 1);
        assert!(!result.is_empty());
        let scores: Vec<f64> = result.iter().map(|m| m.overall_score()).collect();
        let mut sorted = scores.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        assert_eq!(scores, sorted);
    }

    #[test]
    fn test_excludes_modifiers() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        let mut events = vec![
            crate::capture::events::KeyEvent { key: "shift".into(), key_code: None, event_type: crate::capture::events::EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            crate::capture::events::KeyEvent { key: "a".into(), key_code: Some(65), event_type: crate::capture::events::EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            crate::capture::events::KeyEvent { key: "b".into(), key_code: Some(66), event_type: crate::capture::events::EventType::Press, timestamp_ms: 1200.0, session_id: sid },
        ];
        let mut t = 1300.0f64;
        for _ in 0..10 {
            events.push(crate::capture::events::KeyEvent { key: "a".into(), key_code: Some(65), event_type: crate::capture::events::EventType::Press, timestamp_ms: t, session_id: sid });
            t += 120.0;
            events.push(crate::capture::events::KeyEvent { key: "b".into(), key_code: Some(66), event_type: crate::capture::events::EventType::Press, timestamp_ms: t, session_id: sid });
            t += 120.0;
        }
        db.insert_events_batch(&events).unwrap();
        let result = compute_key_metrics(&db, None, None, 1);
        let keys: Vec<&str> = result.iter().map(|m| m.key.as_str()).collect();
        assert!(!keys.contains(&"shift"));
    }

    #[test]
    fn test_error_rate_detection() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        let mut events = Vec::new();
        let mut t = 1000.0f64;
        for i in 0..20 {
            events.push(crate::capture::events::KeyEvent { key: "a".into(), key_code: Some(65), event_type: crate::capture::events::EventType::Press, timestamp_ms: t, session_id: sid });
            t += 120.0;
            if i % 2 == 0 {
                events.push(crate::capture::events::KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: crate::capture::events::EventType::Press, timestamp_ms: t, session_id: sid });
                t += 100.0;
            }
        }
        db.insert_events_batch(&events).unwrap();
        let result = compute_key_metrics(&db, None, None, 1);
        let a = result.iter().find(|m| m.key == "a").unwrap();
        assert!(a.error_rate > 0.0);
    }

    #[test]
    fn test_min_samples_filter() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            crate::capture::events::KeyEvent { key: "z".into(), key_code: Some(90), event_type: crate::capture::events::EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            crate::capture::events::KeyEvent { key: "a".into(), key_code: Some(65), event_type: crate::capture::events::EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            crate::capture::events::KeyEvent { key: "z".into(), key_code: Some(90), event_type: crate::capture::events::EventType::Press, timestamp_ms: 1200.0, session_id: sid },
        ]).unwrap();
        let result = compute_key_metrics(&db, None, None, 5);
        assert!(!result.iter().any(|m| m.key == "z"));
    }

    #[test]
    fn test_large_dataset() {
        let (db, _d) = testutil::large_db();
        let result = compute_key_metrics(&db, None, None, 5);
        assert!(result.len() > 10);
        for m in &result {
            assert!(m.avg_latency_ms > 0.0);
            assert!(m.count > 0);
        }
    }

    #[test]
    fn test_wpm_empty() {
        let (db, _d) = testutil::tmp_db();
        assert_eq!(compute_wpm(&db, None, None), 0.0);
    }

    #[test]
    fn test_wpm_with_data() {
        let (db, _d) = testutil::populated_db();
        let wpm = compute_wpm(&db, None, None);
        assert!(wpm > 30.0 && wpm < 200.0);
    }

    #[test]
    fn test_wpm_large() {
        let (db, _d) = testutil::large_db();
        assert!(compute_wpm(&db, None, None) > 0.0);
    }

    #[test]
    fn test_accuracy_empty() {
        let (db, _d) = testutil::tmp_db();
        assert_eq!(compute_accuracy(&db, None, None), 100.0);
    }

    #[test]
    fn test_accuracy_perfect() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        let events: Vec<_> = (0..10).map(|i| crate::capture::events::KeyEvent {
            key: "a".into(), key_code: Some(65), event_type: crate::capture::events::EventType::Press,
            timestamp_ms: i as f64 * 100.0, session_id: sid,
        }).collect();
        db.insert_events_batch(&events).unwrap();
        assert_eq!(compute_accuracy(&db, None, None), 100.0);
    }

    #[test]
    fn test_accuracy_with_errors() {
        let (db, _d) = testutil::populated_db();
        let acc = compute_accuracy(&db, None, None);
        assert!(acc > 80.0 && acc < 100.0);
    }
}
