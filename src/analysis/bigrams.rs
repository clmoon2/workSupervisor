use std::collections::HashMap;

use crate::analysis::fingers::{is_same_finger, is_same_hand};
use crate::analysis::metrics::{MAX_GAP_MS, MIN_GAP_MS, SKIP_KEYS};
use crate::storage::database::Database;

#[derive(Debug, Clone)]
pub struct BigramMetrics {
    pub key_from: String,
    pub key_to: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub median_latency_ms: f64,
    pub p95_latency_ms: f64,
    pub std_dev_ms: f64,
}

impl BigramMetrics {
    pub fn pair(&self) -> String {
        format!("{}{}", self.key_from, self.key_to)
    }

    pub fn same_finger(&self) -> bool {
        is_same_finger(&self.key_from, &self.key_to)
    }

    pub fn same_hand(&self) -> bool {
        is_same_hand(&self.key_from, &self.key_to)
    }

    pub fn transition_type(&self) -> &'static str {
        if self.same_finger() { "same-finger" }
        else if self.same_hand() { "same-hand" }
        else { "alternating" }
    }
}

fn median(sorted: &[f64]) -> f64 {
    let n = sorted.len();
    if n == 0 { return 0.0; }
    if n % 2 == 0 { (sorted[n / 2 - 1] + sorted[n / 2]) / 2.0 } else { sorted[n / 2] }
}

fn std_dev(values: &[f64], mean: f64) -> f64 {
    if values.len() < 2 { return 0.0; }
    let var = values.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (values.len() - 1) as f64;
    var.sqrt()
}

pub fn compute_bigram_metrics(db: &Database, session_id: Option<i64>, since_ms: Option<f64>, min_samples: usize) -> Vec<BigramMetrics> {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    if events.len() < 2 { return vec![]; }

    let mut bigram_lats: HashMap<(String, String), Vec<f64>> = HashMap::new();
    let mut prev: Option<&crate::storage::database::KeystrokeRow> = None;

    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) { prev = Some(ev); continue; }
        if let Some(p) = prev {
            if !SKIP_KEYS.contains(p.key.as_str()) {
                let gap = ev.timestamp_ms - p.timestamp_ms;
                if gap > MIN_GAP_MS && gap < MAX_GAP_MS {
                    bigram_lats.entry((p.key.clone(), ev.key.clone())).or_default().push(gap);
                }
            }
        }
        prev = Some(ev);
    }

    let mut results: Vec<BigramMetrics> = Vec::new();
    for ((kf, kt), lats) in &bigram_lats {
        if lats.len() < min_samples { continue; }
        if kf == "backspace" || kt == "backspace" { continue; }

        let mut sorted = lats.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let p95_idx = ((sorted.len() as f64 * 0.95) as usize).min(sorted.len() - 1);
        let mean = sorted.iter().sum::<f64>() / sorted.len() as f64;

        results.push(BigramMetrics {
            key_from: kf.clone(),
            key_to: kt.clone(),
            count: lats.len() as i64,
            avg_latency_ms: mean,
            median_latency_ms: median(&sorted),
            p95_latency_ms: sorted[p95_idx],
            std_dev_ms: std_dev(&sorted, mean),
        });
    }

    results.sort_by(|a, b| b.median_latency_ms.partial_cmp(&a.median_latency_ms).unwrap());
    results
}

#[derive(Debug, Clone)]
pub struct TrigramMetrics {
    pub keys: (String, String, String),
    pub count: i64,
    pub avg_latency_ms: f64,
}

pub fn compute_trigram_metrics(db: &Database, session_id: Option<i64>, since_ms: Option<f64>, min_samples: usize) -> Vec<TrigramMetrics> {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    let filtered: Vec<_> = events.iter()
        .filter(|e| !SKIP_KEYS.contains(e.key.as_str()) && e.key != "backspace")
        .collect();
    if filtered.len() < 3 { return vec![]; }

    let mut tri_lats: HashMap<(String, String, String), Vec<f64>> = HashMap::new();
    for i in 0..filtered.len() - 2 {
        let (a, b, c) = (filtered[i], filtered[i + 1], filtered[i + 2]);
        let gap_ab = b.timestamp_ms - a.timestamp_ms;
        let gap_bc = c.timestamp_ms - b.timestamp_ms;
        if gap_ab > MIN_GAP_MS && gap_ab < MAX_GAP_MS && gap_bc > MIN_GAP_MS && gap_bc < MAX_GAP_MS {
            tri_lats.entry((a.key.clone(), b.key.clone(), c.key.clone())).or_default().push(gap_ab + gap_bc);
        }
    }

    let mut results: Vec<TrigramMetrics> = tri_lats.into_iter()
        .filter(|(_, lats)| lats.len() >= min_samples)
        .map(|(keys, lats)| {
            let mean = lats.iter().sum::<f64>() / lats.len() as f64;
            TrigramMetrics { keys, count: lats.len() as i64, avg_latency_ms: mean }
        })
        .collect();

    results.sort_by(|a, b| b.avg_latency_ms.partial_cmp(&a.avg_latency_ms).unwrap());
    results
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::capture::events::{EventType, KeyEvent};
    use crate::testutil;

    #[test]
    fn test_transition_type_same_finger() {
        let b = BigramMetrics { key_from: "e".into(), key_to: "d".into(), count: 10, avg_latency_ms: 200.0, median_latency_ms: 190.0, p95_latency_ms: 300.0, std_dev_ms: 40.0 };
        assert!(b.same_finger());
        assert_eq!(b.transition_type(), "same-finger");
    }

    #[test]
    fn test_transition_type_same_hand() {
        let b = BigramMetrics { key_from: "e".into(), key_to: "r".into(), count: 10, avg_latency_ms: 150.0, median_latency_ms: 140.0, p95_latency_ms: 200.0, std_dev_ms: 30.0 };
        assert!(!b.same_finger());
        assert!(b.same_hand());
        assert_eq!(b.transition_type(), "same-hand");
    }

    #[test]
    fn test_transition_type_alternating() {
        let b = BigramMetrics { key_from: "a".into(), key_to: "j".into(), count: 10, avg_latency_ms: 100.0, median_latency_ms: 95.0, p95_latency_ms: 150.0, std_dev_ms: 20.0 };
        assert!(!b.same_finger());
        assert!(!b.same_hand());
        assert_eq!(b.transition_type(), "alternating");
    }

    #[test]
    fn test_pair_property() {
        let b = BigramMetrics { key_from: "t".into(), key_to: "h".into(), count: 10, avg_latency_ms: 100.0, median_latency_ms: 95.0, p95_latency_ms: 150.0, std_dev_ms: 20.0 };
        assert_eq!(b.pair(), "th");
    }

    #[test]
    fn test_empty_db() {
        let (db, _d) = testutil::tmp_db();
        assert!(compute_bigram_metrics(&db, None, None, 5).is_empty());
    }

    #[test]
    fn test_with_data() {
        let (db, _d) = testutil::populated_db();
        let result = compute_bigram_metrics(&db, None, None, 1);
        assert!(!result.is_empty());
        let medians: Vec<f64> = result.iter().map(|b| b.median_latency_ms).collect();
        let mut sorted = medians.clone();
        sorted.sort_by(|a, b| b.partial_cmp(a).unwrap());
        assert_eq!(medians, sorted);
    }

    #[test]
    fn test_excludes_backspace_pairs() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        let mut events = Vec::new();
        let mut t = 1000.0f64;
        for _ in 0..10 {
            events.push(KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: t, session_id: sid });
            t += 100.0;
            events.push(KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: t, session_id: sid });
            t += 100.0;
        }
        db.insert_events_batch(&events).unwrap();
        let result = compute_bigram_metrics(&db, None, None, 1);
        for b in &result {
            assert!(!b.pair().contains("backspace"));
        }
    }

    #[test]
    fn test_min_samples() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
        ]).unwrap();
        assert!(compute_bigram_metrics(&db, None, None, 5).is_empty());
    }

    #[test]
    fn test_large_dataset() {
        let (db, _d) = testutil::large_db();
        assert!(compute_bigram_metrics(&db, None, None, 5).len() > 20);
    }

    #[test]
    fn test_trigram_empty() {
        let (db, _d) = testutil::tmp_db();
        assert!(compute_trigram_metrics(&db, None, None, 5).is_empty());
    }

    #[test]
    fn test_trigram_with_data() {
        let (db, _d) = testutil::populated_db();
        let result = compute_trigram_metrics(&db, None, None, 1);
        for tri in &result {
            assert!(tri.avg_latency_ms > 0.0);
        }
    }

    #[test]
    fn test_trigram_large() {
        let (db, _d) = testutil::large_db();
        let result = compute_trigram_metrics(&db, None, None, 3);
        assert!(!result.is_empty());
        let lats: Vec<f64> = result.iter().map(|t| t.avg_latency_ms).collect();
        let mut sorted = lats.clone();
        sorted.sort_by(|a, b| b.partial_cmp(a).unwrap());
        assert_eq!(lats, sorted);
    }
}
