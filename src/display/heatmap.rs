use crate::analysis::metrics::KeyMetrics;

const ROWS: &[&[&str]] = &[
    &["`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "="],
    &["q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "[", "]", "\\"],
    &["a", "s", "d", "f", "g", "h", "j", "k", "l", ";", "'"],
    &["z", "x", "c", "v", "b", "n", "m", ",", ".", "/"],
];
const ROW_INDENT: &[&str] = &["", " ", "  ", "   "];

pub fn render_heatmap(key_metrics: &[KeyMetrics], mode: &str) -> String {
    let metrics_map: std::collections::HashMap<&str, &KeyMetrics> =
        key_metrics.iter().map(|m| (m.key.as_str(), m)).collect();

    let scores: std::collections::HashMap<&str, f64> = metrics_map.iter().map(|(k, m)| {
        let score = if mode == "accuracy" { 1.0 - m.error_rate } else { m.speed_score() };
        (*k, score)
    }).collect();

    let (_lo, _hi) = if scores.is_empty() {
        (0.0, 1.0)
    } else {
        let vals: Vec<f64> = scores.values().copied().collect();
        (vals.iter().cloned().fold(f64::INFINITY, f64::min), vals.iter().cloned().fold(f64::NEG_INFINITY, f64::max))
    };

    let mode_label = if mode == "accuracy" { "accuracy" } else { "speed" };
    let mut out = format!("  Keyboard Heatmap  ({})\n\n", mode_label);

    for (row_idx, keys) in ROWS.iter().enumerate() {
        out.push_str(ROW_INDENT[row_idx]);
        for key in *keys {
            let display = if key.len() == 1 { format!(" {} ", key) } else { format!(" {}", key) };
            if scores.contains_key(key) {
                out.push_str(&display);
            } else {
                out.push_str(&display);
            }
        }
        out.push('\n');
    }

    out.push_str("\n  slow --- mid --- fast");
    out
}

pub fn render_mini_heatmap(key_metrics: &[KeyMetrics]) -> String {
    if key_metrics.is_empty() { return "No data".into(); }

    let metrics_map: std::collections::HashMap<&str, &KeyMetrics> =
        key_metrics.iter().map(|m| (m.key.as_str(), m)).collect();

    let chars = "qwertyuiopasdfghjklzxcvbnm";
    let blocks = [' ', '░', '▒', '▓', '█'];

    let scores: Vec<f64> = chars.chars()
        .filter_map(|c| {
            let s = c.to_string();
            metrics_map.get(s.as_str()).map(|m| m.speed_score())
        })
        .collect();

    if scores.is_empty() { return "No letter data".into(); }

    let lo = scores.iter().cloned().fold(f64::INFINITY, f64::min);
    let hi = scores.iter().cloned().fold(f64::NEG_INFINITY, f64::max);

    let mut result = String::new();
    for c in chars.chars() {
        let s = c.to_string();
        if let Some(m) = metrics_map.get(s.as_str()) {
            let score = m.speed_score();
            let t = if (hi - lo).abs() < f64::EPSILON { 0.5 } else { (score - lo) / (hi - lo) };
            let idx = ((t * (blocks.len() - 1) as f64) as usize).min(blocks.len() - 1);
            result.push(blocks[idx]);
        } else {
            result.push(' ');
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_metrics(keys: &[(&str, f64)]) -> Vec<KeyMetrics> {
        keys.iter().map(|(k, lat)| KeyMetrics {
            key: k.to_string(), count: 100,
            avg_latency_ms: *lat, median_latency_ms: *lat,
            p95_latency_ms: lat * 1.5, std_dev_ms: lat * 0.2,
            error_rate: 0.02,
        }).collect()
    }

    #[test]
    fn test_empty_metrics() {
        let result = render_heatmap(&[], "speed");
        assert!(!result.is_empty());
    }

    #[test]
    fn test_speed_mode() {
        let m = make_metrics(&[("a", 100.0), ("s", 150.0), ("d", 200.0)]);
        let result = render_heatmap(&m, "speed");
        assert!(result.contains("a"));
        assert!(result.contains("speed"));
    }

    #[test]
    fn test_accuracy_mode() {
        let m = make_metrics(&[("a", 100.0)]);
        let result = render_heatmap(&m, "accuracy");
        assert!(result.contains("accuracy"));
    }

    #[test]
    fn test_all_keys_rendered() {
        let all: Vec<(&str, f64)> = "qwertyuiopasdfghjklzxcvbnm".chars()
            .enumerate()
            .map(|(i, c)| {
                // leak to get &'static str -- fine in tests
                let s: &str = Box::leak(c.to_string().into_boxed_str());
                (s, 100.0 + i as f64 * 10.0)
            })
            .collect();
        let m = make_metrics(&all);
        let result = render_heatmap(&m, "speed");
        for c in "qwertyuiopasdfghjklzxcvbnm".chars() {
            assert!(result.contains(c), "missing '{}'", c);
        }
    }

    #[test]
    fn test_contains_legend() {
        let m = make_metrics(&[("a", 100.0), ("z", 300.0)]);
        let result = render_heatmap(&m, "speed");
        assert!(result.contains("slow"));
        assert!(result.contains("fast"));
    }

    #[test]
    fn test_mini_empty() {
        assert_eq!(render_mini_heatmap(&[]), "No data");
    }

    #[test]
    fn test_mini_basic() {
        let m = make_metrics(&[("a", 100.0), ("b", 200.0), ("c", 300.0)]);
        let result = render_mini_heatmap(&m);
        assert!(!result.is_empty());
    }

    #[test]
    fn test_mini_length() {
        let all: Vec<(&str, f64)> = "qwertyuiopasdfghjklzxcvbnm".chars()
            .map(|c| {
                let s: &str = Box::leak(c.to_string().into_boxed_str());
                (s, 100.0 + c as u8 as f64)
            })
            .collect();
        let m = make_metrics(&all);
        let result = render_mini_heatmap(&m);
        assert_eq!(result.chars().count(), 26);
    }
}
