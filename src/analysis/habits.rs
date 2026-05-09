//! Habit analysis -- long-term usage patterns across days and weeks.
//!
//! Combines keyboard, mouse, and window data to build a picture of
//! how you use your computer over time.

use std::collections::HashMap;

use anyhow::Result;
use chrono::{DateTime, TimeZone, Timelike};

use crate::storage::database::Database;

/// Idle threshold: no keyboard or mouse activity for this long = idle.
pub const IDLE_THRESHOLD_MS: f64 = 120_000.0; // 2 minutes

#[derive(Debug, Clone)]
pub struct HourlyBucket {
    pub hour: u32, // 0-23
    pub keystrokes: i64,
    pub clicks: i64,
    pub scrolls: i64,
    pub active_ms: f64,
}

#[derive(Debug, Clone)]
pub struct AppUsage {
    pub process_name: String,
    pub total_ms: f64,
    pub segments: i64,
    pub keystrokes: i64,
    pub clicks: i64,
}

impl AppUsage {
    pub fn total_minutes(&self) -> f64 {
        self.total_ms / 60_000.0
    }
}

#[derive(Debug, Clone)]
pub struct DaySummary {
    pub date: String, // YYYY-MM-DD
    pub total_active_ms: f64,
    pub total_idle_ms: f64,
    pub keystrokes: i64,
    pub mouse_clicks: i64,
    pub mouse_scrolls: i64,
    pub mouse_distance_px: f64,
    pub window_switches: i64,
    pub top_apps: Vec<AppUsage>,
    pub hourly: Vec<HourlyBucket>,
}

impl DaySummary {
    pub fn total_active_hours(&self) -> f64 {
        self.total_active_ms / 3_600_000.0
    }

    pub fn total_idle_hours(&self) -> f64 {
        self.total_idle_ms / 3_600_000.0
    }
}

#[derive(Debug, Clone)]
pub struct HabitReport {
    pub days: Vec<DaySummary>,
    pub total_keystrokes: i64,
    pub total_clicks: i64,
    pub total_scrolls: i64,
    pub total_distance_px: f64,
    pub total_active_ms: f64,
    pub total_idle_ms: f64,
    pub avg_daily_active_hours: f64,
    pub peak_hour: u32,
    pub most_used_app: String,
    pub window_switches_per_hour: f64,
}

fn ms_to_date(ms: f64) -> String {
    let secs = (ms / 1000.0) as i64;
    let dt = DateTime::from_timestamp(secs, 0).unwrap_or_default();
    dt.format("%Y-%m-%d").to_string()
}

fn ms_to_hour(ms: f64) -> u32 {
    let secs = (ms / 1000.0) as i64;
    // Use local time for hour-of-day
    let dt = chrono::Local.timestamp_opt(secs, 0).unwrap();
    dt.hour()
}

/// Compute active and idle time from combined event streams.
pub fn compute_active_idle(
    key_timestamps: &[f64],
    mouse_timestamps: &[f64],
) -> (f64, f64) {
    let mut all: Vec<f64> = key_timestamps.iter().chain(mouse_timestamps.iter()).copied().collect();
    all.sort_by(|a, b| a.partial_cmp(b).unwrap());

    if all.len() < 2 {
        return (0.0, 0.0);
    }

    let mut active_ms = 0.0;
    let mut idle_ms = 0.0;
    for i in 1..all.len() {
        let gap = all[i] - all[i - 1];
        if gap <= IDLE_THRESHOLD_MS {
            active_ms += gap;
        } else {
            idle_ms += gap;
        }
    }

    (active_ms, idle_ms)
}

/// Compute a full summary for a single day.
pub fn compute_day_summary(
    db: &Database,
    day_start_ms: f64,
    day_end_ms: f64,
    date_str: &str,
) -> Result<DaySummary> {
    let all_keys = db.get_press_events(None, Some(day_start_ms))?;
    let key_events: Vec<_> = all_keys.into_iter().filter(|e| e.timestamp_ms < day_end_ms).collect();

    let all_mouse = db.get_mouse_events(None, Some(day_start_ms), None)?;
    let mouse_events: Vec<_> = all_mouse.into_iter().filter(|e| e.timestamp_ms < day_end_ms).collect();

    let mouse_clicks: Vec<_> = mouse_events.iter()
        .filter(|e| e.event_type == "click" && e.pressed == Some(true))
        .collect();
    let mouse_scrolls: Vec<_> = mouse_events.iter()
        .filter(|e| e.event_type == "scroll")
        .collect();
    let move_samples: Vec<_> = mouse_events.iter()
        .filter(|e| e.event_type == "move_sample")
        .collect();

    // Mouse distance
    let mut distance = 0.0f64;
    for i in 1..move_samples.len() {
        let dx = (move_samples[i].x - move_samples[i - 1].x) as f64;
        let dy = (move_samples[i].y - move_samples[i - 1].y) as f64;
        distance += (dx * dx + dy * dy).sqrt();
    }

    // Active/idle time
    let key_ts: Vec<f64> = key_events.iter().map(|e| e.timestamp_ms).collect();
    let mouse_ts: Vec<f64> = mouse_events.iter().map(|e| e.timestamp_ms).collect();
    let (active_ms, idle_ms) = compute_active_idle(&key_ts, &mouse_ts);

    // Window activity
    let all_windows = db.get_window_activity(None, Some(day_start_ms))?;
    let window_acts: Vec<_> = all_windows.into_iter().filter(|a| a.started_ms < day_end_ms).collect();
    let window_switches = (window_acts.len() as i64 - 1).max(0);

    // Per-app usage
    let mut app_map: HashMap<String, AppUsage> = HashMap::new();
    for act in &window_acts {
        let name = act.process_name.as_deref().unwrap_or("(unknown)").to_string();
        let app = app_map.entry(name.clone()).or_insert(AppUsage {
            process_name: name,
            total_ms: 0.0, segments: 0, keystrokes: 0, clicks: 0,
        });
        app.segments += 1;
        if let Some(ended) = act.ended_ms {
            let start = act.started_ms.max(day_start_ms);
            let end = ended.min(day_end_ms);
            app.total_ms += (end - start).max(0.0);
        }
    }

    // Attribute keystrokes to apps by timestamp overlap
    for ev in &key_events {
        for act in &window_acts {
            let ended = act.ended_ms.unwrap_or(f64::INFINITY);
            if act.started_ms <= ev.timestamp_ms && ev.timestamp_ms <= ended {
                let name = act.process_name.as_deref().unwrap_or("(unknown)");
                if let Some(app) = app_map.get_mut(name) {
                    app.keystrokes += 1;
                }
                break;
            }
        }
    }

    // Attribute clicks to apps
    for ev in &mouse_clicks {
        for act in &window_acts {
            let ended = act.ended_ms.unwrap_or(f64::INFINITY);
            if act.started_ms <= ev.timestamp_ms && ev.timestamp_ms <= ended {
                let name = act.process_name.as_deref().unwrap_or("(unknown)");
                if let Some(app) = app_map.get_mut(name) {
                    app.clicks += 1;
                }
                break;
            }
        }
    }

    let mut top_apps: Vec<AppUsage> = app_map.into_values().collect();
    top_apps.sort_by(|a, b| b.total_ms.partial_cmp(&a.total_ms).unwrap());
    top_apps.truncate(10);

    // Hourly breakdown
    let mut hourly_map: HashMap<u32, HourlyBucket> = HashMap::new();
    for ev in &key_events {
        let h = ms_to_hour(ev.timestamp_ms);
        let bucket = hourly_map.entry(h).or_insert(HourlyBucket {
            hour: h, keystrokes: 0, clicks: 0, scrolls: 0, active_ms: 0.0,
        });
        bucket.keystrokes += 1;
    }
    for ev in &mouse_clicks {
        let h = ms_to_hour(ev.timestamp_ms);
        let bucket = hourly_map.entry(h).or_insert(HourlyBucket {
            hour: h, keystrokes: 0, clicks: 0, scrolls: 0, active_ms: 0.0,
        });
        bucket.clicks += 1;
    }
    for ev in &mouse_scrolls {
        let h = ms_to_hour(ev.timestamp_ms);
        let bucket = hourly_map.entry(h).or_insert(HourlyBucket {
            hour: h, keystrokes: 0, clicks: 0, scrolls: 0, active_ms: 0.0,
        });
        bucket.scrolls += ev.scroll_dy.abs();
    }

    let mut hourly: Vec<HourlyBucket> = hourly_map.into_values().collect();
    hourly.sort_by_key(|b| b.hour);

    let scroll_total: i64 = mouse_scrolls.iter().map(|e| e.scroll_dy.abs()).sum();

    Ok(DaySummary {
        date: date_str.to_string(),
        total_active_ms: active_ms,
        total_idle_ms: idle_ms,
        keystrokes: key_events.len() as i64,
        mouse_clicks: mouse_clicks.len() as i64,
        mouse_scrolls: scroll_total,
        mouse_distance_px: distance,
        window_switches,
        top_apps,
        hourly,
    })
}

/// Build a multi-day habit report.
pub fn compute_habit_report(
    db: &Database,
    days: u64,
    since_ms: Option<f64>,
) -> Result<HabitReport> {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs_f64();
    let now_ms = now * 1000.0;
    let since = since_ms.unwrap_or_else(|| (now - days as f64 * 86400.0) * 1000.0);

    let mut day_summaries: Vec<DaySummary> = Vec::new();
    let mut current_ms = since;

    while current_ms < now_ms {
        let date_str = ms_to_date(current_ms);
        let secs = (current_ms / 1000.0) as i64;
        let dt = DateTime::from_timestamp(secs, 0).unwrap_or_default();
        let next_day = (dt.date_naive() + chrono::Duration::days(1))
            .and_hms_opt(0, 0, 0).unwrap();
        let next_day_ms = next_day.and_utc().timestamp() as f64 * 1000.0;

        let day_end = next_day_ms.min(now_ms);
        let summary = compute_day_summary(db, current_ms, day_end, &date_str)?;

        if summary.keystrokes > 0 || summary.mouse_clicks > 0 {
            day_summaries.push(summary);
        }

        current_ms = next_day_ms;
    }

    if day_summaries.is_empty() {
        return Ok(HabitReport {
            days: vec![],
            total_keystrokes: 0, total_clicks: 0, total_scrolls: 0,
            total_distance_px: 0.0, total_active_ms: 0.0, total_idle_ms: 0.0,
            avg_daily_active_hours: 0.0, peak_hour: 12, most_used_app: String::new(),
            window_switches_per_hour: 0.0,
        });
    }

    let total_keys: i64 = day_summaries.iter().map(|d| d.keystrokes).sum();
    let total_clicks: i64 = day_summaries.iter().map(|d| d.mouse_clicks).sum();
    let total_scrolls: i64 = day_summaries.iter().map(|d| d.mouse_scrolls).sum();
    let total_distance: f64 = day_summaries.iter().map(|d| d.mouse_distance_px).sum();
    let total_active: f64 = day_summaries.iter().map(|d| d.total_active_ms).sum();
    let total_idle: f64 = day_summaries.iter().map(|d| d.total_idle_ms).sum();
    let total_switches: i64 = day_summaries.iter().map(|d| d.window_switches).sum();

    // Peak hour
    let mut hour_totals: HashMap<u32, i64> = HashMap::new();
    for d in &day_summaries {
        for h in &d.hourly {
            *hour_totals.entry(h.hour).or_insert(0) += h.keystrokes + h.clicks;
        }
    }
    let peak_hour = hour_totals.iter()
        .max_by_key(|(_, v)| *v)
        .map(|(k, _)| *k)
        .unwrap_or(12);

    // Most used app
    let mut app_totals: HashMap<String, f64> = HashMap::new();
    for d in &day_summaries {
        for app in &d.top_apps {
            *app_totals.entry(app.process_name.clone()).or_insert(0.0) += app.total_ms;
        }
    }
    let most_used = app_totals.iter()
        .max_by(|a, b| a.1.partial_cmp(b.1).unwrap())
        .map(|(k, _)| k.clone())
        .unwrap_or_default();

    let active_days = day_summaries.len() as f64;
    let avg_daily_active = if active_days > 0.0 {
        total_active / active_days / 3_600_000.0
    } else {
        0.0
    };

    let switches_per_hour = if total_active > 0.0 {
        total_switches as f64 / (total_active / 3_600_000.0)
    } else {
        0.0
    };

    Ok(HabitReport {
        days: day_summaries,
        total_keystrokes: total_keys,
        total_clicks: total_clicks,
        total_scrolls: total_scrolls,
        total_distance_px: total_distance,
        total_active_ms: total_active,
        total_idle_ms: total_idle,
        avg_daily_active_hours: avg_daily_active,
        peak_hour,
        most_used_app: most_used,
        window_switches_per_hour: switches_per_hour,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::capture::events::{EventType, KeyEvent, MouseEvent, MouseEventType};
    use tempfile::TempDir;

    fn tmp_db() -> (Database, TempDir) {
        let dir = TempDir::new().unwrap();
        let db = Database::new(&dir.path().join("test.db")).unwrap();
        (db, dir)
    }

    fn populated_habits_db() -> (Database, TempDir) {
        let (db, dir) = tmp_db();
        let sid = db.start_session(Some("test")).unwrap();

        // Window activity
        let w1 = db.insert_window_activity(sid, "main.py - VS Code", "code.exe", 0.0).unwrap();
        db.end_window_activity(w1, 2000.0).unwrap();
        let w2 = db.insert_window_activity(sid, "Google Chrome", "chrome.exe", 2000.0).unwrap();
        db.end_window_activity(w2, 4000.0).unwrap();
        let w3 = db.insert_window_activity(sid, "main.py - VS Code", "code.exe", 4000.0).unwrap();
        db.end_window_activity(w3, 6000.0).unwrap();

        // Keystrokes in code.exe segments
        let mut key_events = Vec::new();
        for i in 0..20 {
            key_events.push(KeyEvent {
                key: ((b'a' + (i % 26) as u8) as char).to_string(),
                key_code: Some(65 + (i % 26)),
                event_type: EventType::Press,
                timestamp_ms: 100.0 + i as f64 * 90.0,
                session_id: sid,
            });
        }
        for i in 0..20 {
            key_events.push(KeyEvent {
                key: ((b'a' + (i % 26) as u8) as char).to_string(),
                key_code: Some(65 + (i % 26)),
                event_type: EventType::Press,
                timestamp_ms: 4100.0 + i as f64 * 90.0,
                session_id: sid,
            });
        }
        db.insert_events_batch(&key_events).unwrap();

        // Mouse events
        let mut mouse_events = Vec::new();

        // Clicks in code.exe segment 1
        for i in 0..5 {
            mouse_events.push(MouseEvent {
                event_type: MouseEventType::Click,
                x: 100 + i * 50, y: 200,
                button: Some("left".into()), pressed: Some(true),
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: 500.0 + i as f64 * 300.0,
                session_id: sid,
            });
            mouse_events.push(MouseEvent {
                event_type: MouseEventType::Click,
                x: 100 + i * 50, y: 200,
                button: Some("left".into()), pressed: Some(false),
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: 550.0 + i as f64 * 300.0,
                session_id: sid,
            });
        }

        // Right click
        mouse_events.push(MouseEvent {
            event_type: MouseEventType::Click,
            x: 300, y: 400,
            button: Some("right".into()), pressed: Some(true),
            scroll_dx: 0, scroll_dy: 0,
            timestamp_ms: 1800.0, session_id: sid,
        });

        // Scrolling in chrome.exe
        for i in 0..10 {
            mouse_events.push(MouseEvent {
                event_type: MouseEventType::Scroll,
                x: 500, y: 300,
                button: None, pressed: None,
                scroll_dx: 0, scroll_dy: -3,
                timestamp_ms: 2100.0 + i as f64 * 150.0,
                session_id: sid,
            });
        }

        // Clicks in chrome.exe
        for i in 0..3 {
            mouse_events.push(MouseEvent {
                event_type: MouseEventType::Click,
                x: 400, y: 500,
                button: Some("left".into()), pressed: Some(true),
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: 3000.0 + i as f64 * 200.0,
                session_id: sid,
            });
        }

        // Move samples
        let positions = [(0i64, 0i64), (100, 50), (300, 100), (600, 200), (800, 400), (1000, 500)];
        for (i, (x, y)) in positions.iter().enumerate() {
            mouse_events.push(MouseEvent {
                event_type: MouseEventType::MoveSample,
                x: *x, y: *y,
                button: None, pressed: None,
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: i as f64 * 1000.0 + 50.0,
                session_id: sid,
            });
        }

        db.insert_mouse_events_batch(&mouse_events).unwrap();
        db.end_session(sid).unwrap();
        (db, dir)
    }

    #[test]
    fn test_compute_active_idle_all_active() {
        let keys: Vec<f64> = (0..10).map(|i| i as f64 * 100.0).collect();
        let (active, idle) = compute_active_idle(&keys, &[]);
        assert_eq!(active, 900.0);
        assert_eq!(idle, 0.0);
    }

    #[test]
    fn test_compute_active_idle_with_gap() {
        let keys = vec![0.0, 100.0, 500_000.0, 500_100.0];
        let (active, idle) = compute_active_idle(&keys, &[]);
        assert_eq!(active, 200.0);
        assert_eq!(idle, 499_900.0);
    }

    #[test]
    fn test_compute_active_idle_combined() {
        let keys = vec![0.0, 200.0];
        let mouse = vec![100.0, 300.0];
        let (active, idle) = compute_active_idle(&keys, &mouse);
        assert_eq!(active, 300.0);
        assert_eq!(idle, 0.0);
    }

    #[test]
    fn test_compute_active_idle_empty() {
        let (active, idle) = compute_active_idle(&[], &[]);
        assert_eq!(active, 0.0);
        assert_eq!(idle, 0.0);
    }

    #[test]
    fn test_day_summary() {
        let (db, _d) = populated_habits_db();
        let summary = compute_day_summary(&db, 0.0, 10000.0, "2026-03-29").unwrap();
        assert_eq!(summary.date, "2026-03-29");
        assert_eq!(summary.keystrokes, 40);
        assert_eq!(summary.mouse_clicks, 9);
        assert_eq!(summary.mouse_scrolls, 30);
        assert!(summary.mouse_distance_px > 0.0);
        assert_eq!(summary.window_switches, 2);
    }

    #[test]
    fn test_day_summary_has_apps() {
        let (db, _d) = populated_habits_db();
        let summary = compute_day_summary(&db, 0.0, 10000.0, "2026-03-29").unwrap();
        let app_names: Vec<&str> = summary.top_apps.iter().map(|a| a.process_name.as_str()).collect();
        assert!(app_names.contains(&"code.exe"));
        assert!(app_names.contains(&"chrome.exe"));
    }

    #[test]
    fn test_day_summary_app_keystrokes() {
        let (db, _d) = populated_habits_db();
        let summary = compute_day_summary(&db, 0.0, 10000.0, "2026-03-29").unwrap();
        let code_app = summary.top_apps.iter().find(|a| a.process_name == "code.exe").unwrap();
        let chrome_app = summary.top_apps.iter().find(|a| a.process_name == "chrome.exe").unwrap();
        assert_eq!(code_app.keystrokes, 40);
        assert_eq!(chrome_app.keystrokes, 0);
    }

    #[test]
    fn test_day_summary_empty() {
        let (db, _d) = tmp_db();
        let summary = compute_day_summary(&db, 0.0, 10000.0, "2026-03-29").unwrap();
        assert_eq!(summary.keystrokes, 0);
        assert_eq!(summary.mouse_clicks, 0);
    }

    #[test]
    fn test_habit_report_empty() {
        let (db, _d) = tmp_db();
        let report = compute_habit_report(&db, 7, None).unwrap();
        assert!(report.days.is_empty());
        assert_eq!(report.total_keystrokes, 0);
    }

    #[test]
    fn test_habit_report_with_data() {
        let (db, _d) = populated_habits_db();
        let report = compute_habit_report(&db, 1, Some(0.0)).unwrap();
        assert_eq!(report.total_keystrokes, 40);
        assert_eq!(report.total_clicks, 9);
        assert_eq!(report.total_scrolls, 30);
        assert!(report.total_distance_px > 0.0);
    }
}
