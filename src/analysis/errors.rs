use crate::analysis::metrics::SKIP_KEYS;
use crate::storage::database::Database;

#[derive(Debug, Clone)]
pub struct ErrorBurst {
    pub timestamp_ms: f64,
    pub length: usize,
    pub preceding_keys: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct ErrorSummary {
    pub total_keystrokes: i64,
    pub total_backspaces: i64,
    pub backspace_rate: f64,
    pub avg_burst_length: f64,
    pub max_burst_length: usize,
    pub bursts: Vec<ErrorBurst>,
    pub worst_keys: Vec<(String, f64)>,
}

pub fn analyze_errors(db: &Database, session_id: Option<i64>, since_ms: Option<f64>) -> ErrorSummary {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();

    let mut total = 0i64;
    let mut backspaces = 0i64;
    let mut bursts: Vec<ErrorBurst> = Vec::new();
    let mut current_burst = 0usize;
    let mut preceding: Vec<String> = Vec::new();
    let mut burst_start_ts = 0.0f64;

    let mut key_counts: std::collections::HashMap<String, i64> = std::collections::HashMap::new();
    let mut key_errors: std::collections::HashMap<String, i64> = std::collections::HashMap::new();

    let mut prev: Option<&crate::storage::database::KeystrokeRow> = None;
    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) { prev = Some(ev); continue; }
        total += 1;

        if ev.key == "backspace" {
            backspaces += 1;
            if current_burst == 0 { burst_start_ts = ev.timestamp_ms; }
            current_burst += 1;

            if let Some(p) = prev {
                if p.key != "backspace" && !SKIP_KEYS.contains(p.key.as_str()) {
                    *key_errors.entry(p.key.clone()).or_insert(0) += 1;
                }
            }
        } else {
            if current_burst > 0 {
                bursts.push(ErrorBurst {
                    timestamp_ms: burst_start_ts,
                    length: current_burst,
                    preceding_keys: preceding.iter().rev().take(5).rev().cloned().collect(),
                });
                current_burst = 0;
            }
            *key_counts.entry(ev.key.clone()).or_insert(0) += 1;
            preceding.push(ev.key.clone());
            if preceding.len() > 20 { preceding.drain(..preceding.len() - 20); }
        }
        prev = Some(ev);
    }

    if current_burst > 0 {
        bursts.push(ErrorBurst {
            timestamp_ms: burst_start_ts,
            length: current_burst,
            preceding_keys: preceding.iter().rev().take(5).rev().cloned().collect(),
        });
    }

    let mut worst_keys: Vec<(String, f64)> = key_counts.iter()
        .filter(|(_, c)| **c >= 5)
        .map(|(k, c)| {
            let err = *key_errors.get(k).unwrap_or(&0) as f64;
            (k.clone(), err / *c as f64)
        })
        .collect();
    worst_keys.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
    worst_keys.truncate(20);

    let burst_lengths: Vec<usize> = bursts.iter().map(|b| b.length).collect();
    let avg_burst = if burst_lengths.is_empty() { 0.0 } else {
        burst_lengths.iter().sum::<usize>() as f64 / burst_lengths.len() as f64
    };
    let max_burst = burst_lengths.iter().copied().max().unwrap_or(0);

    ErrorSummary {
        total_keystrokes: total,
        total_backspaces: backspaces,
        backspace_rate: if total > 0 { backspaces as f64 / total as f64 } else { 0.0 },
        avg_burst_length: avg_burst,
        max_burst_length: max_burst,
        bursts,
        worst_keys,
    }
}

#[derive(Debug, Clone)]
pub struct Hesitation {
    pub timestamp_ms: f64,
    pub gap_ms: f64,
    pub before_key: String,
    pub after_key: String,
}

pub fn find_hesitations(db: &Database, threshold_ms: f64, session_id: Option<i64>, since_ms: Option<f64>) -> Vec<Hesitation> {
    let events = db.get_press_events(session_id, since_ms).unwrap_or_default();
    let mut result = Vec::new();
    let mut prev: Option<&crate::storage::database::KeystrokeRow> = None;

    for ev in &events {
        if SKIP_KEYS.contains(ev.key.as_str()) { prev = Some(ev); continue; }
        if let Some(p) = prev {
            if !SKIP_KEYS.contains(p.key.as_str()) {
                let gap = ev.timestamp_ms - p.timestamp_ms;
                if gap >= threshold_ms && p.key != "space" && p.key != "enter" && ev.key != "space" && ev.key != "enter" {
                    result.push(Hesitation {
                        timestamp_ms: ev.timestamp_ms,
                        gap_ms: (gap * 10.0).round() / 10.0,
                        before_key: p.key.clone(),
                        after_key: ev.key.clone(),
                    });
                }
            }
        }
        prev = Some(ev);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::capture::events::{EventType, KeyEvent};
    use crate::testutil;

    #[test]
    fn test_empty_db() {
        let (db, _d) = testutil::tmp_db();
        let r = analyze_errors(&db, None, None);
        assert_eq!(r.total_keystrokes, 0);
        assert_eq!(r.total_backspaces, 0);
        assert_eq!(r.backspace_rate, 0.0);
    }

    #[test]
    fn test_no_errors() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1200.0, session_id: sid },
        ]).unwrap();
        let r = analyze_errors(&db, None, None);
        assert_eq!(r.total_backspaces, 0);
        assert!(r.bursts.is_empty());
    }

    #[test]
    fn test_single_backspace() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1200.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1300.0, session_id: sid },
        ]).unwrap();
        let r = analyze_errors(&db, None, None);
        assert_eq!(r.total_backspaces, 1);
        assert_eq!(r.bursts.len(), 1);
        assert_eq!(r.bursts[0].length, 1);
    }

    #[test]
    fn test_burst_detection() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1200.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1300.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1400.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1500.0, session_id: sid },
            KeyEvent { key: "d".into(), key_code: Some(68), event_type: EventType::Press, timestamp_ms: 1600.0, session_id: sid },
        ]).unwrap();
        let r = analyze_errors(&db, None, None);
        assert_eq!(r.total_backspaces, 3);
        assert_eq!(r.bursts.len(), 1);
        assert_eq!(r.bursts[0].length, 3);
        assert_eq!(r.max_burst_length, 3);
    }

    #[test]
    fn test_multiple_bursts() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1200.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1300.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1400.0, session_id: sid },
            KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 1500.0, session_id: sid },
            KeyEvent { key: "d".into(), key_code: Some(68), event_type: EventType::Press, timestamp_ms: 1600.0, session_id: sid },
        ]).unwrap();
        let r = analyze_errors(&db, None, None);
        assert_eq!(r.bursts.len(), 2);
        assert_eq!(r.bursts[0].length, 1);
        assert_eq!(r.bursts[1].length, 2);
    }

    #[test]
    fn test_worst_keys() {
        let (db, _d) = testutil::populated_db();
        let r = analyze_errors(&db, None, None);
        assert!(!r.worst_keys.is_empty());
        let rates: Vec<f64> = r.worst_keys.iter().map(|(_, r)| *r).collect();
        let mut sorted = rates.clone();
        sorted.sort_by(|a, b| b.partial_cmp(a).unwrap());
        assert_eq!(rates, sorted);
    }

    #[test]
    fn test_large_dataset() {
        let (db, _d) = testutil::large_db();
        let r = analyze_errors(&db, None, None);
        assert!(r.total_keystrokes > 0);
        assert!(r.backspace_rate >= 0.0 && r.backspace_rate <= 1.0);
    }

    // Hesitation tests

    #[test]
    fn test_hesitation_empty() {
        let (db, _d) = testutil::tmp_db();
        assert!(find_hesitations(&db, 500.0, None, None).is_empty());
    }

    #[test]
    fn test_no_hesitations() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1200.0, session_id: sid },
        ]).unwrap();
        assert!(find_hesitations(&db, 500.0, None, None).is_empty());
    }

    #[test]
    fn test_detects_hesitation() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 1900.0, session_id: sid },
            KeyEvent { key: "d".into(), key_code: Some(68), event_type: EventType::Press, timestamp_ms: 2000.0, session_id: sid },
        ]).unwrap();
        let r = find_hesitations(&db, 500.0, None, None);
        assert_eq!(r.len(), 1);
        assert_eq!(r[0].before_key, "b");
        assert_eq!(r[0].after_key, "c");
        assert_eq!(r[0].gap_ms, 800.0);
    }

    #[test]
    fn test_ignores_word_boundaries() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "space".into(), key_code: Some(32), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1900.0, session_id: sid },
        ]).unwrap();
        assert!(find_hesitations(&db, 500.0, None, None).is_empty());
    }

    #[test]
    fn test_custom_threshold() {
        let (db, _d) = testutil::tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1300.0, session_id: sid },
        ]).unwrap();
        assert!(!find_hesitations(&db, 200.0, None, None).is_empty());
        assert!(find_hesitations(&db, 500.0, None, None).is_empty());
    }
}
