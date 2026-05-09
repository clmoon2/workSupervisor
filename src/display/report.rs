use crate::analysis::bigrams::compute_bigram_metrics;
use crate::analysis::fingers::{compute_finger_stats, Finger, KeyMetricInput};
use crate::analysis::metrics::{compute_accuracy, compute_key_metrics, compute_wpm};
use crate::analysis::recommendations::generate_recommendations;
use crate::storage::database::Database;

pub fn format_report(db: &Database, session_id: Option<i64>, since_ms: Option<f64>) -> String {
    let key_metrics = compute_key_metrics(db, session_id, since_ms, 5);
    let bigram_metrics = compute_bigram_metrics(db, session_id, since_ms, 5);
    let wpm = compute_wpm(db, session_id, since_ms);
    let accuracy = compute_accuracy(db, session_id, since_ms);
    let recs = generate_recommendations(db, session_id, since_ms, 8);

    if key_metrics.is_empty() {
        return "Not enough data for analysis. Start capturing with 'keylog capture'.".into();
    }

    let total_keys: i64 = key_metrics.iter().map(|m| m.count).sum();
    let sessions = db.get_sessions(100).unwrap_or_default();

    let mut out = String::new();
    out.push_str("=== Typing Analysis ===\n\n");
    out.push_str(&format!("  WPM: {:.1}    Accuracy: {:.1}%    Keystrokes: {}    Sessions: {}\n\n",
        wpm, accuracy, total_keys, sessions.len()));

    // Weakest keys
    out.push_str("--- Weakest Keys (worst first) ---\n");
    out.push_str(&format!("{:<6} {:>10} {:>10} {:>10} {:>10} {:>8}\n", "Key", "Median", "P95", "Acc%", "Consist", "Count"));
    for m in key_metrics.iter().take(10) {
        out.push_str(&format!("{:<6} {:>10.0} {:>10.0} {:>9.1}% {:>10.2} {:>8}\n",
            m.key, m.median_latency_ms, m.p95_latency_ms,
            (1.0 - m.error_rate) * 100.0, m.consistency(), m.count));
    }

    // Slowest bigrams
    if !bigram_metrics.is_empty() {
        out.push_str("\n--- Slowest Bigrams ---\n");
        out.push_str(&format!("{:<6} {:>10} {:>10} {:>12} {:>8}\n", "Pair", "Median", "P95", "Type", "Count"));
        for b in bigram_metrics.iter().take(10) {
            out.push_str(&format!("{:<6} {:>10.0} {:>10.0} {:>12} {:>8}\n",
                b.pair(), b.median_latency_ms, b.p95_latency_ms, b.transition_type(), b.count));
        }
    }

    // Finger stats
    let km_inputs: Vec<KeyMetricInput> = key_metrics.iter().map(|m| KeyMetricInput {
        key: m.key.clone(), count: m.count, avg_latency_ms: m.avg_latency_ms, error_rate: m.error_rate,
    }).collect();
    let finger_stats = compute_finger_stats(&km_inputs, total_keys);

    if !finger_stats.is_empty() {
        out.push_str("\n--- Finger Performance ---\n");
        out.push_str(&format!("{:<10} {:>8} {:>12} {:>10}\n", "Finger", "Load%", "Avg Speed", "Err%"));
        for f in &finger_stats {
            if f.finger == Finger::Thumb { continue; }
            out.push_str(&format!("{:<10} {:>7.1}% {:>11.0} {:>9.1}%\n",
                f.name, f.load_pct, f.avg_latency_ms, f.error_rate * 100.0));
        }
    }

    // Recommendations
    if !recs.is_empty() {
        out.push_str("\n--- Recommendations ---\n");
        for r in &recs {
            out.push_str(&format!("  {}. {} -- {}\n", r.priority, r.title, r.detail));
        }
    }

    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil;

    #[test]
    fn test_empty_db() {
        let (db, _d) = testutil::tmp_db();
        let report = format_report(&db, None, None);
        assert!(report.contains("Not enough data"));
    }

    #[test]
    fn test_with_data() {
        let (db, _d) = testutil::populated_db();
        let report = format_report(&db, None, None);
        assert!(report.contains("WPM"));
        assert!(report.contains("Accuracy"));
    }

    #[test]
    fn test_large_dataset() {
        let (db, _d) = testutil::large_db();
        let report = format_report(&db, None, None);
        assert!(report.contains("Typing Analysis"));
        assert!(report.contains("Weakest Keys"));
        assert!(report.contains("Recommendations"));
    }

    #[test]
    fn test_session_filter() {
        let (db, _d) = testutil::populated_db();
        let sessions = db.get_sessions(50).unwrap();
        let sid = sessions[0].id;
        let report = format_report(&db, Some(sid), None);
        assert!(report.contains("WPM"));
    }
}
