use std::collections::HashSet;

use crate::analysis::bigrams::compute_bigram_metrics;
use crate::analysis::errors::analyze_errors;
use crate::analysis::fingers::{compute_finger_stats, Finger, KeyMetricInput};
use crate::analysis::metrics::compute_key_metrics;
use crate::storage::database::Database;

#[derive(Debug, Clone)]
pub struct Recommendation {
    pub priority: usize,
    pub category: String,
    pub title: String,
    pub detail: String,
    pub practice_keys: Vec<String>,
}

pub fn generate_recommendations(db: &Database, session_id: Option<i64>, since_ms: Option<f64>, max_recs: usize) -> Vec<Recommendation> {
    let key_metrics = compute_key_metrics(db, session_id, since_ms, 5);
    let bigram_metrics = compute_bigram_metrics(db, session_id, since_ms, 5);
    let error_summary = analyze_errors(db, session_id, since_ms);

    if key_metrics.is_empty() {
        return vec![Recommendation {
            priority: 1,
            category: "general".into(),
            title: "Not enough data yet".into(),
            detail: "Keep typing! Need at least a few hundred keystrokes for meaningful analysis.".into(),
            practice_keys: vec![],
        }];
    }

    let mut recs: Vec<Recommendation> = Vec::new();
    let mut priority = 1usize;

    // Weakest keys
    let worst_keys = &key_metrics[..key_metrics.len().min(5)];
    let avg_score = key_metrics.iter().map(|m| m.overall_score()).sum::<f64>() / key_metrics.len() as f64;
    let truly_weak: Vec<_> = worst_keys.iter().filter(|m| m.overall_score() < avg_score * 0.7).collect();

    if !truly_weak.is_empty() {
        let keys_str: String = truly_weak.iter().map(|m| format!("'{}'", m.key)).collect::<Vec<_>>().join(", ");
        let speeds_str: String = truly_weak.iter().map(|m| format!("{}={:.0}ms", m.key, m.median_latency_ms)).collect::<Vec<_>>().join(", ");
        recs.push(Recommendation {
            priority,
            category: "key".into(),
            title: format!("Weak keys: {}", keys_str),
            detail: format!("These keys are significantly slower than your average. Speeds: {}.", speeds_str),
            practice_keys: truly_weak.iter().map(|m| m.key.clone()).collect(),
        });
        priority += 1;
    }

    // Error-prone keys
    let high_error: Vec<_> = error_summary.worst_keys.iter().filter(|(_, r)| *r > 0.05).take(5).collect();
    if !high_error.is_empty() {
        let keys_str: String = high_error.iter().map(|(k, r)| format!("'{}' ({:.1}%)", k, r * 100.0)).collect::<Vec<_>>().join(", ");
        recs.push(Recommendation {
            priority,
            category: "key".into(),
            title: "High error-rate keys".into(),
            detail: format!("You frequently mistype these keys: {}. Slow down on these until accuracy improves.", keys_str),
            practice_keys: high_error.iter().map(|(k, _)| k.clone()).collect(),
        });
        priority += 1;
    }

    // Slowest bigrams
    let worst_bigrams = &bigram_metrics[..bigram_metrics.len().min(10)];
    let same_finger_bg: Vec<_> = worst_bigrams.iter().filter(|b| b.same_finger()).collect();
    let same_hand_bg: Vec<_> = worst_bigrams.iter().filter(|b| b.same_hand() && !b.same_finger()).collect();

    if !same_finger_bg.is_empty() {
        let pairs_str: String = same_finger_bg.iter().take(5).map(|b| format!("'{}' ({:.0}ms)", b.pair(), b.median_latency_ms)).collect::<Vec<_>>().join(", ");
        let mut keys: HashSet<String> = HashSet::new();
        for b in same_finger_bg.iter().take(5) { keys.insert(b.key_from.clone()); keys.insert(b.key_to.clone()); }
        recs.push(Recommendation {
            priority,
            category: "bigram".into(),
            title: "Slow same-finger bigrams".into(),
            detail: format!("Same-finger transitions are your bottleneck: {}.", pairs_str),
            practice_keys: keys.into_iter().collect(),
        });
        priority += 1;
    }

    if !same_hand_bg.is_empty() {
        let pairs_str: String = same_hand_bg.iter().take(5).map(|b| format!("'{}' ({:.0}ms)", b.pair(), b.median_latency_ms)).collect::<Vec<_>>().join(", ");
        let mut keys: HashSet<String> = HashSet::new();
        for b in same_hand_bg.iter().take(5) { keys.insert(b.key_from.clone()); keys.insert(b.key_to.clone()); }
        recs.push(Recommendation {
            priority,
            category: "bigram".into(),
            title: "Slow same-hand transitions".into(),
            detail: format!("These same-hand pairs are slowing you down: {}.", pairs_str),
            practice_keys: keys.into_iter().collect(),
        });
        priority += 1;
    }

    // Finger analysis
    let total_presses: i64 = key_metrics.iter().map(|m| m.count).sum();
    let km_inputs: Vec<KeyMetricInput> = key_metrics.iter().map(|m| KeyMetricInput {
        key: m.key.clone(), count: m.count, avg_latency_ms: m.avg_latency_ms, error_rate: m.error_rate,
    }).collect();
    let finger_stats = compute_finger_stats(&km_inputs, total_presses);

    if !finger_stats.is_empty() {
        let avg_lat = finger_stats.iter().map(|f| f.avg_latency_ms).sum::<f64>() / finger_stats.len() as f64;
        let slow_fingers: Vec<_> = finger_stats.iter().filter(|f| f.avg_latency_ms > avg_lat * 1.3 && f.finger != Finger::Thumb).collect();

        if !slow_fingers.is_empty() {
            let names: String = slow_fingers.iter().map(|f| format!("{} ({:.0}ms)", f.name, f.avg_latency_ms)).collect::<Vec<_>>().join(", ");
            recs.push(Recommendation {
                priority,
                category: "finger".into(),
                title: "Slow fingers".into(),
                detail: format!("These fingers are notably slower: {}. Consider targeted finger exercises.", names),
                practice_keys: vec![],
            });
            priority += 1;
        }

        let high_err_fingers: Vec<_> = finger_stats.iter()
            .filter(|f| f.error_rate > error_summary.backspace_rate * 1.5 && f.finger != Finger::Thumb)
            .collect();

        if !high_err_fingers.is_empty() {
            let names: String = high_err_fingers.iter().map(|f| format!("{} ({:.1}%)", f.name, f.error_rate * 100.0)).collect::<Vec<_>>().join(", ");
            recs.push(Recommendation {
                priority,
                category: "finger".into(),
                title: "Inaccurate fingers".into(),
                detail: format!("Error rates are high for: {}. Your overall rate is {:.1}%.", names, error_summary.backspace_rate * 100.0),
                practice_keys: vec![],
            });
            priority += 1;
        }
    }

    // General tips
    if error_summary.backspace_rate > 0.08 {
        recs.push(Recommendation {
            priority,
            category: "general".into(),
            title: "High overall error rate".into(),
            detail: format!("Your backspace rate is {:.1}%. Try slowing down by 10-15% to build accuracy.", error_summary.backspace_rate * 100.0),
            practice_keys: vec![],
        });
        priority += 1;
    }

    if error_summary.avg_burst_length > 3.0 {
        recs.push(Recommendation {
            priority,
            category: "general".into(),
            title: "Long correction bursts".into(),
            detail: format!("Average correction burst is {:.1} backspaces. Try catching errors earlier.", error_summary.avg_burst_length),
            practice_keys: vec![],
        });
        let _ = priority;
    }

    recs.truncate(max_recs);
    recs
}

pub fn get_practice_keys(db: &Database, session_id: Option<i64>, since_ms: Option<f64>, count: usize) -> Vec<String> {
    let recs = generate_recommendations(db, session_id, since_ms, 8);
    let mut keys = Vec::new();
    let mut seen = HashSet::new();
    for rec in &recs {
        for k in &rec.practice_keys {
            if seen.insert(k.clone()) {
                keys.push(k.clone());
            }
            if keys.len() >= count { return keys; }
        }
    }
    keys
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil;

    #[test]
    fn test_empty_db() {
        let (db, _d) = testutil::tmp_db();
        let recs = generate_recommendations(&db, None, None, 8);
        assert_eq!(recs.len(), 1);
        assert_eq!(recs[0].category, "general");
        assert!(recs[0].title.contains("Not enough data"));
    }

    #[test]
    fn test_with_data() {
        let (db, _d) = testutil::populated_db();
        let recs = generate_recommendations(&db, None, None, 8);
        // Small dataset may not trigger specific recs
        if !recs.is_empty() {
            let priorities: Vec<usize> = recs.iter().map(|r| r.priority).collect();
            let mut sorted = priorities.clone();
            sorted.sort();
            assert_eq!(priorities, sorted);
        }
    }

    #[test]
    fn test_large_dataset_has_recs() {
        let (db, _d) = testutil::large_db();
        let recs = generate_recommendations(&db, None, None, 8);
        assert!(!recs.is_empty());
    }

    #[test]
    fn test_large_dataset() {
        let (db, _d) = testutil::large_db();
        let recs = generate_recommendations(&db, None, None, 8);
        let _categories: HashSet<&str> = recs.iter().map(|r| r.category.as_str()).collect();
        assert!(!recs.is_empty());
        // Should have at least one non-general recommendation with 5000 keystrokes
        assert!(recs.len() > 1 || recs[0].category != "general");
    }

    #[test]
    fn test_max_recs_limit() {
        let (db, _d) = testutil::large_db();
        let recs = generate_recommendations(&db, None, None, 3);
        assert!(recs.len() <= 3);
    }

    #[test]
    fn test_recommendation_structure() {
        let (db, _d) = testutil::large_db();
        let recs = generate_recommendations(&db, None, None, 8);
        for r in &recs {
            assert!(["key", "bigram", "finger", "general"].contains(&r.category.as_str()));
            assert!(!r.title.is_empty());
            assert!(!r.detail.is_empty());
        }
    }

    #[test]
    fn test_get_practice_keys_empty() {
        let (db, _d) = testutil::tmp_db();
        assert!(get_practice_keys(&db, None, None, 5).is_empty());
    }

    #[test]
    fn test_get_practice_keys_with_data() {
        let (db, _d) = testutil::large_db();
        let keys = get_practice_keys(&db, None, None, 5);
        assert!(keys.len() <= 5);
    }

    #[test]
    fn test_get_practice_keys_no_duplicates() {
        let (db, _d) = testutil::large_db();
        let keys = get_practice_keys(&db, None, None, 20);
        let set: HashSet<&str> = keys.iter().map(|k| k.as_str()).collect();
        assert_eq!(keys.len(), set.len());
    }
}
