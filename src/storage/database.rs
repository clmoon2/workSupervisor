use std::path::{Path, PathBuf};

use anyhow::Result;
use chrono::Utc;
use rusqlite::{params, Connection};

use crate::capture::events::{KeyEvent, MouseEvent};

const SCHEMA: &str = r#"
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_time TEXT NOT NULL,
    end_time TEXT,
    total_keystrokes INTEGER DEFAULT 0,
    context TEXT
);
CREATE TABLE IF NOT EXISTS keystrokes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    key_code INTEGER,
    event_type TEXT NOT NULL,
    timestamp_ms REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_ks_session ON keystrokes(session_id);
CREATE INDEX IF NOT EXISTS idx_ks_ts ON keystrokes(timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_ks_key ON keystrokes(key);
CREATE TABLE IF NOT EXISTS key_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period TEXT NOT NULL,
    period_start TEXT NOT NULL,
    key TEXT NOT NULL,
    count INTEGER NOT NULL,
    avg_latency_ms REAL,
    median_latency_ms REAL,
    p95_latency_ms REAL,
    std_dev_ms REAL,
    error_rate REAL,
    UNIQUE(period, period_start, key)
);
CREATE TABLE IF NOT EXISTS bigram_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period TEXT NOT NULL,
    period_start TEXT NOT NULL,
    key_from TEXT NOT NULL,
    key_to TEXT NOT NULL,
    count INTEGER NOT NULL,
    avg_latency_ms REAL,
    median_latency_ms REAL,
    p95_latency_ms REAL,
    std_dev_ms REAL,
    UNIQUE(period, period_start, key_from, key_to)
);

CREATE TABLE IF NOT EXISTS window_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    window_title TEXT,
    process_name TEXT,
    started_ms REAL NOT NULL,
    ended_ms REAL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_wa_session ON window_activity(session_id);
CREATE INDEX IF NOT EXISTS idx_wa_time ON window_activity(started_ms);

CREATE TABLE IF NOT EXISTS window_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL UNIQUE,
    match_field TEXT NOT NULL DEFAULT 'process_name',
    is_typing INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS mouse_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    button TEXT,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    pressed INTEGER,
    scroll_dx INTEGER DEFAULT 0,
    scroll_dy INTEGER DEFAULT 0,
    timestamp_ms REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_me_session ON mouse_events(session_id);
CREATE INDEX IF NOT EXISTS idx_me_ts ON mouse_events(timestamp_ms);
CREATE INDEX IF NOT EXISTS idx_me_type ON mouse_events(event_type);
"#;

#[derive(Debug, Clone)]
pub struct KeystrokeRow {
    pub id: i64,
    pub session_id: i64,
    pub key: String,
    pub key_code: Option<i32>,
    pub event_type: String,
    pub timestamp_ms: f64,
}

#[derive(Debug, Clone)]
pub struct SessionRow {
    pub id: i64,
    pub start_time: String,
    pub end_time: Option<String>,
    pub total_keystrokes: i64,
    pub context: Option<String>,
}

pub struct Database {
    conn: Connection,
    pub path: PathBuf,
}

impl Database {
    pub fn new(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let conn = Connection::open(path)?;
        conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;")?;
        conn.execute_batch(SCHEMA)?;
        Ok(Database { conn, path: path.to_path_buf() })
    }

    // -- sessions ---

    pub fn start_session(&self, context: Option<&str>) -> Result<i64> {
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "INSERT INTO sessions (start_time, context) VALUES (?1, ?2)",
            params![now, context],
        )?;
        Ok(self.conn.last_insert_rowid())
    }

    pub fn end_session(&self, session_id: i64) -> Result<()> {
        let count: i64 = self.conn.query_row(
            "SELECT COUNT(*) FROM keystrokes WHERE session_id = ?1",
            params![session_id],
            |row| row.get(0),
        )?;
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "UPDATE sessions SET end_time = ?1, total_keystrokes = ?2 WHERE id = ?3",
            params![now, count, session_id],
        )?;
        Ok(())
    }

    pub fn get_sessions(&self, limit: i64) -> Result<Vec<SessionRow>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, start_time, end_time, total_keystrokes, context FROM sessions ORDER BY id DESC LIMIT ?1"
        )?;
        let rows = stmt.query_map(params![limit], |row| {
            Ok(SessionRow {
                id: row.get(0)?,
                start_time: row.get(1)?,
                end_time: row.get(2)?,
                total_keystrokes: row.get(3)?,
                context: row.get(4)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    // -- keystrokes ---

    pub fn insert_events_batch(&self, events: &[KeyEvent]) -> Result<()> {
        if events.is_empty() {
            return Ok(());
        }
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut stmt = tx.prepare_cached(
                "INSERT INTO keystrokes (session_id, key, key_code, event_type, timestamp_ms) VALUES (?1, ?2, ?3, ?4, ?5)"
            )?;
            for e in events {
                stmt.execute(params![e.session_id, e.key, e.key_code, e.event_type.as_str(), e.timestamp_ms])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn get_press_events(&self, session_id: Option<i64>, since_ms: Option<f64>) -> Result<Vec<KeystrokeRow>> {
        let mut query = "SELECT id, session_id, key, key_code, event_type, timestamp_ms FROM keystrokes WHERE event_type = 'press'".to_string();
        let mut param_values: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

        if let Some(sid) = session_id {
            query.push_str(&format!(" AND session_id = ?{}", param_values.len() + 1));
            param_values.push(Box::new(sid));
        }
        if let Some(since) = since_ms {
            query.push_str(&format!(" AND timestamp_ms >= ?{}", param_values.len() + 1));
            param_values.push(Box::new(since));
        }
        query.push_str(" ORDER BY timestamp_ms ASC");

        let params_ref: Vec<&dyn rusqlite::types::ToSql> = param_values.iter().map(|p| p.as_ref()).collect();
        let mut stmt = self.conn.prepare(&query)?;
        let rows = stmt.query_map(params_ref.as_slice(), |row| {
            Ok(KeystrokeRow {
                id: row.get(0)?,
                session_id: row.get(1)?,
                key: row.get(2)?,
                key_code: row.get(3)?,
                event_type: row.get(4)?,
                timestamp_ms: row.get(5)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    pub fn get_total_keystrokes(&self, since_ms: Option<f64>) -> Result<i64> {
        match since_ms {
            Some(since) => self.conn.query_row(
                "SELECT COUNT(*) FROM keystrokes WHERE event_type = 'press' AND timestamp_ms >= ?1",
                params![since],
                |row| row.get(0),
            ).map_err(Into::into),
            None => self.conn.query_row(
                "SELECT COUNT(*) FROM keystrokes WHERE event_type = 'press'",
                [],
                |row| row.get(0),
            ).map_err(Into::into),
        }
    }

    // -- materialized stats ---

    pub fn upsert_key_stats(&self, period: &str, period_start: &str, stats: &[KeyStatInput]) -> Result<()> {
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut stmt = tx.prepare_cached(
                "INSERT INTO key_stats (period, period_start, key, count, avg_latency_ms, median_latency_ms, p95_latency_ms, std_dev_ms, error_rate) \
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9) \
                 ON CONFLICT(period, period_start, key) DO UPDATE SET \
                 count=excluded.count, avg_latency_ms=excluded.avg_latency_ms, \
                 median_latency_ms=excluded.median_latency_ms, p95_latency_ms=excluded.p95_latency_ms, \
                 std_dev_ms=excluded.std_dev_ms, error_rate=excluded.error_rate"
            )?;
            for s in stats {
                stmt.execute(params![period, period_start, s.key, s.count, s.avg_latency_ms, s.median_latency_ms, s.p95_latency_ms, s.std_dev_ms, s.error_rate])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn upsert_bigram_stats(&self, period: &str, period_start: &str, stats: &[BigramStatInput]) -> Result<()> {
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut stmt = tx.prepare_cached(
                "INSERT INTO bigram_stats (period, period_start, key_from, key_to, count, avg_latency_ms, median_latency_ms, p95_latency_ms, std_dev_ms) \
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9) \
                 ON CONFLICT(period, period_start, key_from, key_to) DO UPDATE SET \
                 count=excluded.count, avg_latency_ms=excluded.avg_latency_ms, \
                 median_latency_ms=excluded.median_latency_ms, p95_latency_ms=excluded.p95_latency_ms, \
                 std_dev_ms=excluded.std_dev_ms"
            )?;
            for s in stats {
                stmt.execute(params![period, period_start, s.key_from, s.key_to, s.count, s.avg_latency_ms, s.median_latency_ms, s.p95_latency_ms, s.std_dev_ms])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn get_key_stats_history(&self, key: &str, period: &str, limit: i64) -> Result<Vec<KeyStatRow>> {
        let mut stmt = self.conn.prepare(
            "SELECT key, count, avg_latency_ms, median_latency_ms, p95_latency_ms, std_dev_ms, error_rate \
             FROM key_stats WHERE key = ?1 AND period = ?2 ORDER BY period_start DESC LIMIT ?3"
        )?;
        let rows = stmt.query_map(params![key, period, limit], |row| {
            Ok(KeyStatRow {
                key: row.get(0)?,
                count: row.get(1)?,
                avg_latency_ms: row.get(2)?,
                median_latency_ms: row.get(3)?,
                p95_latency_ms: row.get(4)?,
                std_dev_ms: row.get(5)?,
                error_rate: row.get(6)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    // -- window activity ---

    pub fn insert_window_activity(&self, session_id: i64, window_title: &str, process_name: &str, started_ms: f64) -> Result<i64> {
        self.conn.execute(
            "INSERT INTO window_activity (session_id, window_title, process_name, started_ms) VALUES (?1, ?2, ?3, ?4)",
            params![session_id, window_title, process_name, started_ms],
        )?;
        Ok(self.conn.last_insert_rowid())
    }

    pub fn end_window_activity(&self, activity_id: i64, ended_ms: f64) -> Result<()> {
        self.conn.execute(
            "UPDATE window_activity SET ended_ms = ?1 WHERE id = ?2",
            params![ended_ms, activity_id],
        )?;
        Ok(())
    }

    pub fn get_window_rules(&self) -> Result<Vec<WindowRule>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, pattern, match_field, is_typing FROM window_rules ORDER BY id"
        )?;
        let rows = stmt.query_map([], |row| {
            Ok(WindowRule {
                id: row.get(0)?,
                pattern: row.get(1)?,
                match_field: row.get(2)?,
                is_typing: row.get(3)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    pub fn add_window_rule(&self, pattern: &str, is_typing: bool, match_field: &str) -> Result<()> {
        self.conn.execute(
            "INSERT INTO window_rules (pattern, match_field, is_typing) VALUES (?1, ?2, ?3) \
             ON CONFLICT(pattern) DO UPDATE SET is_typing=excluded.is_typing, match_field=excluded.match_field",
            params![pattern, match_field, is_typing as i32],
        )?;
        Ok(())
    }

    pub fn remove_window_rule(&self, pattern: &str) -> Result<bool> {
        let count = self.conn.execute(
            "DELETE FROM window_rules WHERE pattern = ?1",
            params![pattern],
        )?;
        Ok(count > 0)
    }

    pub fn get_window_activity(&self, session_id: Option<i64>, since_ms: Option<f64>) -> Result<Vec<WindowActivityRow>> {
        let mut query = "SELECT id, session_id, window_title, process_name, started_ms, ended_ms FROM window_activity WHERE 1=1".to_string();
        let mut param_values: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

        if let Some(sid) = session_id {
            query.push_str(&format!(" AND session_id = ?{}", param_values.len() + 1));
            param_values.push(Box::new(sid));
        }
        if let Some(since) = since_ms {
            query.push_str(&format!(" AND started_ms >= ?{}", param_values.len() + 1));
            param_values.push(Box::new(since));
        }
        query.push_str(" ORDER BY started_ms ASC");

        let params_ref: Vec<&dyn rusqlite::types::ToSql> = param_values.iter().map(|p| p.as_ref()).collect();
        let mut stmt = self.conn.prepare(&query)?;
        let rows = stmt.query_map(params_ref.as_slice(), |row| {
            Ok(WindowActivityRow {
                id: row.get(0)?,
                session_id: row.get(1)?,
                window_title: row.get(2)?,
                process_name: row.get(3)?,
                started_ms: row.get(4)?,
                ended_ms: row.get(5)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    pub fn get_typing_time_ranges(&self, session_id: Option<i64>, since_ms: Option<f64>) -> Result<Vec<(f64, f64)>> {
        let rules = self.get_window_rules()?;
        let non_typing: Vec<&WindowRule> = rules.iter().filter(|r| !r.is_typing).collect();
        let activities = self.get_window_activity(session_id, since_ms)?;

        let mut ranges = Vec::new();
        for act in &activities {
            let ended = match act.ended_ms {
                Some(e) => e,
                None => continue,
            };
            let excluded = non_typing.iter().any(|rule| {
                let field_val = match rule.match_field.as_str() {
                    "process_name" => act.process_name.as_deref().unwrap_or(""),
                    "window_title" => act.window_title.as_deref().unwrap_or(""),
                    _ => "",
                };
                field_val.to_lowercase().contains(&rule.pattern.to_lowercase())
            });
            if !excluded {
                ranges.push((act.started_ms, ended));
            }
        }
        Ok(ranges)
    }

    pub fn get_press_events_typing_only(&self, session_id: Option<i64>, since_ms: Option<f64>) -> Result<Vec<KeystrokeRow>> {
        let ranges = self.get_typing_time_ranges(session_id, since_ms)?;
        if ranges.is_empty() {
            // No window data -- fall back to all events
            return self.get_press_events(session_id, since_ms);
        }
        let all_events = self.get_press_events(session_id, since_ms)?;
        Ok(all_events.into_iter().filter(|e| {
            ranges.iter().any(|(start, end)| e.timestamp_ms >= *start && e.timestamp_ms <= *end)
        }).collect())
    }

    pub fn get_window_summary(&self, since_ms: Option<f64>) -> Result<Vec<WindowSummaryRow>> {
        let mut query = "SELECT process_name, COUNT(*) as segments, \
            SUM(CASE WHEN ended_ms IS NOT NULL THEN ended_ms - started_ms ELSE 0 END) as total_ms \
            FROM window_activity".to_string();
        let mut param_values: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

        if let Some(since) = since_ms {
            query.push_str(&format!(" WHERE started_ms >= ?{}", param_values.len() + 1));
            param_values.push(Box::new(since));
        }
        query.push_str(" GROUP BY process_name ORDER BY total_ms DESC");

        let params_ref: Vec<&dyn rusqlite::types::ToSql> = param_values.iter().map(|p| p.as_ref()).collect();
        let mut stmt = self.conn.prepare(&query)?;
        let rows = stmt.query_map(params_ref.as_slice(), |row| {
            Ok(WindowSummaryRow {
                process_name: row.get(0)?,
                segments: row.get(1)?,
                total_ms: row.get(2)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    // -- mouse events ---

    pub fn get_mouse_events(&self, session_id: Option<i64>, since_ms: Option<f64>, event_type: Option<&str>) -> Result<Vec<MouseEventRow>> {
        let mut query = "SELECT id, session_id, event_type, button, x, y, pressed, scroll_dx, scroll_dy, timestamp_ms FROM mouse_events WHERE 1=1".to_string();
        let mut param_values: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

        if let Some(sid) = session_id {
            query.push_str(&format!(" AND session_id = ?{}", param_values.len() + 1));
            param_values.push(Box::new(sid));
        }
        if let Some(since) = since_ms {
            query.push_str(&format!(" AND timestamp_ms >= ?{}", param_values.len() + 1));
            param_values.push(Box::new(since));
        }
        if let Some(et) = event_type {
            query.push_str(&format!(" AND event_type = ?{}", param_values.len() + 1));
            param_values.push(Box::new(et.to_string()));
        }
        query.push_str(" ORDER BY timestamp_ms ASC");

        let params_ref: Vec<&dyn rusqlite::types::ToSql> = param_values.iter().map(|p| p.as_ref()).collect();
        let mut stmt = self.conn.prepare(&query)?;
        let rows = stmt.query_map(params_ref.as_slice(), |row| {
            let pressed_raw: Option<i32> = row.get(6)?;
            Ok(MouseEventRow {
                id: row.get(0)?,
                session_id: row.get(1)?,
                event_type: row.get(2)?,
                button: row.get(3)?,
                x: row.get(4)?,
                y: row.get(5)?,
                pressed: pressed_raw.map(|v| v != 0),
                scroll_dx: row.get(7)?,
                scroll_dy: row.get(8)?,
                timestamp_ms: row.get(9)?,
            })
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    pub fn insert_mouse_events_batch(&self, events: &[MouseEvent]) -> Result<()> {
        if events.is_empty() {
            return Ok(());
        }
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut stmt = tx.prepare_cached(
                "INSERT INTO mouse_events (session_id, event_type, button, x, y, pressed, scroll_dx, scroll_dy, timestamp_ms) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)"
            )?;
            for e in events {
                stmt.execute(params![
                    e.session_id,
                    e.event_type.as_str(),
                    e.button.as_deref(),
                    e.x, e.y,
                    e.pressed.map(|b| b as i32),
                    e.scroll_dx, e.scroll_dy,
                    e.timestamp_ms,
                ])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn insert_mouse_event(&self, session_id: i64, event_type: &str, button: Option<&str>, x: i64, y: i64, pressed: Option<bool>, scroll_dx: i64, scroll_dy: i64, timestamp_ms: f64) -> Result<()> {
        self.conn.execute(
            "INSERT INTO mouse_events (session_id, event_type, button, x, y, pressed, scroll_dx, scroll_dy, timestamp_ms) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
            params![session_id, event_type, button, x, y, pressed.map(|b| b as i32), scroll_dx, scroll_dy, timestamp_ms],
        )?;
        Ok(())
    }

    pub fn get_mouse_click_count(&self, since_ms: Option<f64>) -> Result<i64> {
        match since_ms {
            Some(since) => self.conn.query_row(
                "SELECT COUNT(*) FROM mouse_events WHERE event_type = 'click' AND pressed = 1 AND timestamp_ms >= ?1",
                params![since], |row| row.get(0),
            ).map_err(Into::into),
            None => self.conn.query_row(
                "SELECT COUNT(*) FROM mouse_events WHERE event_type = 'click' AND pressed = 1",
                [], |row| row.get(0),
            ).map_err(Into::into),
        }
    }

    pub fn get_mouse_scroll_total(&self, since_ms: Option<f64>) -> Result<i64> {
        match since_ms {
            Some(since) => self.conn.query_row(
                "SELECT COALESCE(SUM(ABS(scroll_dy)), 0) FROM mouse_events WHERE event_type = 'scroll' AND timestamp_ms >= ?1",
                params![since], |row| row.get(0),
            ).map_err(Into::into),
            None => self.conn.query_row(
                "SELECT COALESCE(SUM(ABS(scroll_dy)), 0) FROM mouse_events WHERE event_type = 'scroll'",
                [], |row| row.get(0),
            ).map_err(Into::into),
        }
    }

    pub fn get_mouse_distance(&self, since_ms: Option<f64>) -> Result<f64> {
        let events = self.get_mouse_events(None, since_ms, Some("move_sample"))?;
        if events.len() < 2 {
            return Ok(0.0);
        }
        let mut total = 0.0f64;
        for i in 1..events.len() {
            let dx = (events[i].x - events[i - 1].x) as f64;
            let dy = (events[i].y - events[i - 1].y) as f64;
            total += (dx * dx + dy * dy).sqrt();
        }
        Ok(total)
    }
}

// Input structs for upsert
pub struct KeyStatInput {
    pub key: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub median_latency_ms: f64,
    pub p95_latency_ms: f64,
    pub std_dev_ms: f64,
    pub error_rate: f64,
}

pub struct BigramStatInput {
    pub key_from: String,
    pub key_to: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub median_latency_ms: f64,
    pub p95_latency_ms: f64,
    pub std_dev_ms: f64,
}

#[derive(Debug, Clone)]
pub struct WindowActivityRow {
    pub id: i64,
    pub session_id: i64,
    pub window_title: Option<String>,
    pub process_name: Option<String>,
    pub started_ms: f64,
    pub ended_ms: Option<f64>,
}

#[derive(Debug, Clone)]
pub struct WindowRule {
    pub id: i64,
    pub pattern: String,
    pub match_field: String,
    pub is_typing: bool,
}

#[derive(Debug, Clone)]
pub struct WindowSummaryRow {
    pub process_name: Option<String>,
    pub segments: i64,
    pub total_ms: f64,
}

#[derive(Debug, Clone)]
pub struct MouseEventRow {
    pub id: i64,
    pub session_id: i64,
    pub event_type: String,
    pub button: Option<String>,
    pub x: i64,
    pub y: i64,
    pub pressed: Option<bool>,
    pub scroll_dx: i64,
    pub scroll_dy: i64,
    pub timestamp_ms: f64,
}

#[derive(Debug, Clone)]
pub struct KeyStatRow {
    pub key: String,
    pub count: i64,
    pub avg_latency_ms: f64,
    pub median_latency_ms: f64,
    pub p95_latency_ms: f64,
    pub std_dev_ms: f64,
    pub error_rate: f64,
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::capture::events::EventType;
    use tempfile::TempDir;

    fn tmp_db() -> (Database, TempDir) {
        let dir = TempDir::new().unwrap();
        let db = Database::new(&dir.path().join("test.db")).unwrap();
        (db, dir)
    }

    #[test]
    fn test_creates_db_file() {
        let dir = TempDir::new().unwrap();
        let p = dir.path().join("new.db");
        let _db = Database::new(&p).unwrap();
        assert!(p.exists());
    }

    #[test]
    fn test_creates_parent_dirs() {
        let dir = TempDir::new().unwrap();
        let p = dir.path().join("deep").join("nested").join("test.db");
        let _db = Database::new(&p).unwrap();
        assert!(p.exists());
    }

    #[test]
    fn test_schema_created() {
        let (db, _d) = tmp_db();
        let tables: Vec<String> = db.conn
            .prepare("SELECT name FROM sqlite_master WHERE type='table'").unwrap()
            .query_map([], |r| r.get(0)).unwrap()
            .collect::<std::result::Result<Vec<_>, _>>().unwrap();
        assert!(tables.contains(&"sessions".to_string()));
        assert!(tables.contains(&"keystrokes".to_string()));
        assert!(tables.contains(&"key_stats".to_string()));
        assert!(tables.contains(&"bigram_stats".to_string()));
    }

    #[test]
    fn test_idempotent_init() {
        let dir = TempDir::new().unwrap();
        let p = dir.path().join("idem.db");
        { let _db = Database::new(&p).unwrap(); }
        { let _db = Database::new(&p).unwrap(); } // should not fail
    }

    #[test]
    fn test_start_session() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(Some("test")).unwrap();
        assert!(sid > 0);
    }

    #[test]
    fn test_end_session() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
        ]).unwrap();
        db.end_session(sid).unwrap();
        let sessions = db.get_sessions(50).unwrap();
        assert_eq!(sessions.len(), 1);
        assert!(sessions[0].end_time.is_some());
        assert_eq!(sessions[0].total_keystrokes, 2);
    }

    #[test]
    fn test_multiple_sessions() {
        let (db, _d) = tmp_db();
        let s1 = db.start_session(None).unwrap();
        let s2 = db.start_session(None).unwrap();
        assert_ne!(s1, s2);
        assert_eq!(db.get_sessions(50).unwrap().len(), 2);
    }

    #[test]
    fn test_session_context() {
        let (db, _d) = tmp_db();
        db.start_session(Some("capture")).unwrap();
        let s = db.get_sessions(50).unwrap();
        assert_eq!(s[0].context.as_deref(), Some("capture"));
    }

    #[test]
    fn test_session_no_context() {
        let (db, _d) = tmp_db();
        db.start_session(None).unwrap();
        let s = db.get_sessions(50).unwrap();
        assert!(s[0].context.is_none());
    }

    #[test]
    fn test_insert_single_batch() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Release, timestamp_ms: 1050.0, session_id: sid },
        ]).unwrap();
        let events = db.get_press_events(Some(sid), None).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].key, "a");
    }

    #[test]
    fn test_insert_empty_batch() {
        let (db, _d) = tmp_db();
        db.insert_events_batch(&[]).unwrap();
        assert_eq!(db.get_total_keystrokes(None).unwrap(), 0);
    }

    #[test]
    fn test_get_press_events_ordered() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 3000.0, session_id: sid },
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 2000.0, session_id: sid },
        ]).unwrap();
        let result = db.get_press_events(None, None).unwrap();
        let keys: Vec<&str> = result.iter().map(|r| r.key.as_str()).collect();
        assert_eq!(keys, vec!["a", "b", "c"]);
    }

    #[test]
    fn test_get_press_events_since() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 2000.0, session_id: sid },
            KeyEvent { key: "c".into(), key_code: Some(67), event_type: EventType::Press, timestamp_ms: 3000.0, session_id: sid },
        ]).unwrap();
        assert_eq!(db.get_press_events(None, Some(2000.0)).unwrap().len(), 2);
    }

    #[test]
    fn test_get_press_events_by_session() {
        let (db, _d) = tmp_db();
        let s1 = db.start_session(None).unwrap();
        let s2 = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: s1 },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 2000.0, session_id: s2 },
        ]).unwrap();
        let result = db.get_press_events(Some(s1), None).unwrap();
        assert_eq!(result.len(), 1);
        assert_eq!(result[0].key, "a");
    }

    #[test]
    fn test_total_keystrokes() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Release, timestamp_ms: 1050.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 2000.0, session_id: sid },
        ]).unwrap();
        assert_eq!(db.get_total_keystrokes(None).unwrap(), 2);
    }

    #[test]
    fn test_total_keystrokes_since() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 5000.0, session_id: sid },
        ]).unwrap();
        assert_eq!(db.get_total_keystrokes(Some(3000.0)).unwrap(), 1);
    }

    #[test]
    fn test_upsert_key_stats() {
        let (db, _d) = tmp_db();
        let stats = vec![KeyStatInput {
            key: "a".into(), count: 100, avg_latency_ms: 120.5,
            median_latency_ms: 115.0, p95_latency_ms: 200.0, std_dev_ms: 30.0, error_rate: 0.02,
        }];
        db.upsert_key_stats("daily", "2026-03-28", &stats).unwrap();
        // Upsert again
        let stats2 = vec![KeyStatInput {
            key: "a".into(), count: 150, avg_latency_ms: 120.5,
            median_latency_ms: 115.0, p95_latency_ms: 200.0, std_dev_ms: 30.0, error_rate: 0.02,
        }];
        db.upsert_key_stats("daily", "2026-03-28", &stats2).unwrap();
        let history = db.get_key_stats_history("a", "daily", 30).unwrap();
        assert_eq!(history.len(), 1);
        assert_eq!(history[0].count, 150);
    }

    #[test]
    fn test_upsert_bigram_stats() {
        let (db, _d) = tmp_db();
        let stats = vec![BigramStatInput {
            key_from: "t".into(), key_to: "h".into(), count: 50,
            avg_latency_ms: 100.0, median_latency_ms: 95.0, p95_latency_ms: 160.0, std_dev_ms: 20.0,
        }];
        db.upsert_bigram_stats("daily", "2026-03-28", &stats).unwrap();
    }

    // -- window activity tests ---

    #[test]
    fn test_window_tables_exist() {
        let (db, _d) = tmp_db();
        let tables: Vec<String> = db.conn
            .prepare("SELECT name FROM sqlite_master WHERE type='table'").unwrap()
            .query_map([], |r| r.get(0)).unwrap()
            .collect::<std::result::Result<Vec<_>, _>>().unwrap();
        assert!(tables.contains(&"window_activity".to_string()));
        assert!(tables.contains(&"window_rules".to_string()));
    }

    #[test]
    fn test_insert_window_activity() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        let wid = db.insert_window_activity(sid, "Test Window", "test.exe", 1000.0).unwrap();
        assert!(wid > 0);

        let activities = db.get_window_activity(Some(sid), None).unwrap();
        assert_eq!(activities.len(), 1);
        assert_eq!(activities[0].window_title.as_deref(), Some("Test Window"));
        assert_eq!(activities[0].process_name.as_deref(), Some("test.exe"));
        assert_eq!(activities[0].started_ms, 1000.0);
        assert!(activities[0].ended_ms.is_none());
    }

    #[test]
    fn test_end_window_activity() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        let wid = db.insert_window_activity(sid, "Editor", "code.exe", 1000.0).unwrap();
        db.end_window_activity(wid, 2000.0).unwrap();

        let activities = db.get_window_activity(Some(sid), None).unwrap();
        assert_eq!(activities[0].ended_ms, Some(2000.0));
    }

    #[test]
    fn test_window_activity_ordering() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_window_activity(sid, "C", "c.exe", 3000.0).unwrap();
        db.insert_window_activity(sid, "A", "a.exe", 1000.0).unwrap();
        db.insert_window_activity(sid, "B", "b.exe", 2000.0).unwrap();

        let activities = db.get_window_activity(Some(sid), None).unwrap();
        assert_eq!(activities.len(), 3);
        assert_eq!(activities[0].process_name.as_deref(), Some("a.exe"));
        assert_eq!(activities[2].process_name.as_deref(), Some("c.exe"));
    }

    #[test]
    fn test_window_activity_filter_since() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_window_activity(sid, "Old", "old.exe", 1000.0).unwrap();
        db.insert_window_activity(sid, "New", "new.exe", 5000.0).unwrap();

        let activities = db.get_window_activity(Some(sid), Some(3000.0)).unwrap();
        assert_eq!(activities.len(), 1);
        assert_eq!(activities[0].process_name.as_deref(), Some("new.exe"));
    }

    #[test]
    fn test_window_activity_filter_session() {
        let (db, _d) = tmp_db();
        let s1 = db.start_session(None).unwrap();
        let s2 = db.start_session(None).unwrap();
        db.insert_window_activity(s1, "S1", "s1.exe", 1000.0).unwrap();
        db.insert_window_activity(s2, "S2", "s2.exe", 2000.0).unwrap();

        let activities = db.get_window_activity(Some(s1), None).unwrap();
        assert_eq!(activities.len(), 1);
        assert_eq!(activities[0].process_name.as_deref(), Some("s1.exe"));
    }

    // -- window rules tests ---

    #[test]
    fn test_add_window_rule() {
        let (db, _d) = tmp_db();
        db.add_window_rule("valorant.exe", false, "process_name").unwrap();
        let rules = db.get_window_rules().unwrap();
        assert_eq!(rules.len(), 1);
        assert_eq!(rules[0].pattern, "valorant.exe");
        assert!(!rules[0].is_typing);
        assert_eq!(rules[0].match_field, "process_name");
    }

    #[test]
    fn test_add_window_rule_typing() {
        let (db, _d) = tmp_db();
        db.add_window_rule("code.exe", true, "process_name").unwrap();
        let rules = db.get_window_rules().unwrap();
        assert!(rules[0].is_typing);
    }

    #[test]
    fn test_upsert_window_rule() {
        let (db, _d) = tmp_db();
        db.add_window_rule("game.exe", false, "process_name").unwrap();
        db.add_window_rule("game.exe", true, "process_name").unwrap();
        let rules = db.get_window_rules().unwrap();
        assert_eq!(rules.len(), 1);
        assert!(rules[0].is_typing);
    }

    #[test]
    fn test_remove_window_rule() {
        let (db, _d) = tmp_db();
        db.add_window_rule("game.exe", false, "process_name").unwrap();
        assert!(db.remove_window_rule("game.exe").unwrap());
        assert_eq!(db.get_window_rules().unwrap().len(), 0);
    }

    #[test]
    fn test_remove_nonexistent_rule() {
        let (db, _d) = tmp_db();
        assert!(!db.remove_window_rule("nope.exe").unwrap());
    }

    #[test]
    fn test_multiple_window_rules() {
        let (db, _d) = tmp_db();
        db.add_window_rule("val.exe", false, "process_name").unwrap();
        db.add_window_rule("csgo.exe", false, "process_name").unwrap();
        db.add_window_rule("code.exe", true, "process_name").unwrap();
        assert_eq!(db.get_window_rules().unwrap().len(), 3);
    }

    // -- typing time ranges tests ---

    fn setup_windowed_db() -> (Database, TempDir, i64) {
        let (db, dir) = tmp_db();
        let sid = db.start_session(None).unwrap();

        // Editor: 0-1000, Game: 1000-2000, Editor: 2000-3000
        let w1 = db.insert_window_activity(sid, "Editor", "code.exe", 0.0).unwrap();
        db.end_window_activity(w1, 1000.0).unwrap();
        let w2 = db.insert_window_activity(sid, "VALORANT", "valorant.exe", 1000.0).unwrap();
        db.end_window_activity(w2, 2000.0).unwrap();
        let w3 = db.insert_window_activity(sid, "Editor", "code.exe", 2000.0).unwrap();
        db.end_window_activity(w3, 3000.0).unwrap();

        // 10 keystrokes in each segment
        let mut events = Vec::new();
        for i in 0..10 {
            events.push(KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 50.0 + i as f64 * 100.0, session_id: sid });
        }
        for i in 0..10 {
            events.push(KeyEvent { key: "w".into(), key_code: Some(87), event_type: EventType::Press, timestamp_ms: 1050.0 + i as f64 * 100.0, session_id: sid });
        }
        for i in 0..10 {
            events.push(KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 2050.0 + i as f64 * 100.0, session_id: sid });
        }
        db.insert_events_batch(&events).unwrap();
        (db, dir, sid)
    }

    #[test]
    fn test_typing_ranges_no_rules() {
        let (db, _d, _sid) = setup_windowed_db();
        let ranges = db.get_typing_time_ranges(None, None).unwrap();
        assert_eq!(ranges.len(), 3); // All segments included
    }

    #[test]
    fn test_typing_ranges_exclude_game() {
        let (db, _d, _sid) = setup_windowed_db();
        db.add_window_rule("valorant.exe", false, "process_name").unwrap();
        let ranges = db.get_typing_time_ranges(None, None).unwrap();
        assert_eq!(ranges.len(), 2);
    }

    #[test]
    fn test_typing_ranges_case_insensitive() {
        let (db, _d, _sid) = setup_windowed_db();
        db.add_window_rule("Valorant.EXE", false, "process_name").unwrap();
        let ranges = db.get_typing_time_ranges(None, None).unwrap();
        assert_eq!(ranges.len(), 2);
    }

    #[test]
    fn test_typing_ranges_match_window_title() {
        let (db, _d, _sid) = setup_windowed_db();
        db.add_window_rule("VALORANT", false, "window_title").unwrap();
        let ranges = db.get_typing_time_ranges(None, None).unwrap();
        assert_eq!(ranges.len(), 2);
    }

    #[test]
    fn test_typing_ranges_no_window_data() {
        let (db, _d) = tmp_db();
        let ranges = db.get_typing_time_ranges(None, None).unwrap();
        assert!(ranges.is_empty());
    }

    // -- typing-only event filtering ---

    #[test]
    fn test_typing_only_no_rules_returns_all() {
        let (db, _d, _sid) = setup_windowed_db();
        let all = db.get_press_events(None, None).unwrap();
        let typing = db.get_press_events_typing_only(None, None).unwrap();
        assert_eq!(typing.len(), all.len());
    }

    #[test]
    fn test_typing_only_excludes_game() {
        let (db, _d, _sid) = setup_windowed_db();
        db.add_window_rule("valorant.exe", false, "process_name").unwrap();

        let all = db.get_press_events(None, None).unwrap();
        let typing = db.get_press_events_typing_only(None, None).unwrap();
        assert_eq!(all.len(), 30);
        assert_eq!(typing.len(), 20);
    }

    #[test]
    fn test_typing_only_correct_keys() {
        let (db, _d, _sid) = setup_windowed_db();
        db.add_window_rule("valorant.exe", false, "process_name").unwrap();

        let typing = db.get_press_events_typing_only(None, None).unwrap();
        let keys: std::collections::HashSet<&str> = typing.iter().map(|e| e.key.as_str()).collect();
        assert!(!keys.contains("w")); // w only in game segment
        assert!(keys.contains("a"));
        assert!(keys.contains("b"));
    }

    #[test]
    fn test_typing_only_fallback_no_window_data() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_events_batch(&[
            KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 1000.0, session_id: sid },
            KeyEvent { key: "b".into(), key_code: Some(66), event_type: EventType::Press, timestamp_ms: 1100.0, session_id: sid },
        ]).unwrap();

        let all = db.get_press_events(None, None).unwrap();
        let typing = db.get_press_events_typing_only(None, None).unwrap();
        assert_eq!(typing.len(), all.len());
    }

    // -- window summary ---

    #[test]
    fn test_window_summary() {
        let (db, _d, _sid) = setup_windowed_db();
        let summary = db.get_window_summary(None).unwrap();
        assert!(summary.len() >= 2);

        let code = summary.iter().find(|s| s.process_name.as_deref() == Some("code.exe")).unwrap();
        let val = summary.iter().find(|s| s.process_name.as_deref() == Some("valorant.exe")).unwrap();
        assert_eq!(code.segments, 2);
        assert_eq!(val.segments, 1);
    }

    #[test]
    fn test_window_summary_empty() {
        let (db, _d) = tmp_db();
        assert!(db.get_window_summary(None).unwrap().is_empty());
    }

    #[test]
    fn test_window_summary_since() {
        let (db, _d, _sid) = setup_windowed_db();
        let summary = db.get_window_summary(Some(1500.0)).unwrap();
        // First editor (0-1000) and game (1000-2000) started before 1500,
        // only second editor (2000-3000) started after
        let code = summary.iter().find(|s| s.process_name.as_deref() == Some("code.exe"));
        if let Some(c) = code {
            assert_eq!(c.segments, 1);
        }
    }

    // -- mouse event tests ---

    #[test]
    fn test_mouse_table_exists() {
        let (db, _d) = tmp_db();
        let tables: Vec<String> = db.conn
            .prepare("SELECT name FROM sqlite_master WHERE type='table'").unwrap()
            .query_map([], |r| r.get(0)).unwrap()
            .collect::<std::result::Result<Vec<_>, _>>().unwrap();
        assert!(tables.contains(&"mouse_events".to_string()));
    }

    #[test]
    fn test_insert_mouse_event() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 100, 200, Some(true), 0, 0, 1000.0).unwrap();

        let events = db.get_mouse_events(Some(sid), None, None).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].event_type, "click");
        assert_eq!(events[0].button.as_deref(), Some("left"));
        assert_eq!(events[0].x, 100);
        assert_eq!(events[0].y, 200);
        assert_eq!(events[0].pressed, Some(true));
    }

    #[test]
    fn test_mouse_event_scroll() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "scroll", None, 0, 0, None, 0, -3, 1000.0).unwrap();

        let events = db.get_mouse_events(Some(sid), None, Some("scroll")).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].scroll_dy, -3);
    }

    #[test]
    fn test_mouse_events_filter_type() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "scroll", None, 0, 0, None, 0, -3, 2000.0).unwrap();
        db.insert_mouse_event(sid, "move_sample", None, 100, 200, None, 0, 0, 3000.0).unwrap();

        assert_eq!(db.get_mouse_events(None, None, Some("click")).unwrap().len(), 1);
        assert_eq!(db.get_mouse_events(None, None, Some("scroll")).unwrap().len(), 1);
        assert_eq!(db.get_mouse_events(None, None, Some("move_sample")).unwrap().len(), 1);
    }

    #[test]
    fn test_mouse_events_filter_since() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 5000.0).unwrap();

        assert_eq!(db.get_mouse_events(None, Some(3000.0), None).unwrap().len(), 1);
    }

    #[test]
    fn test_mouse_events_filter_session() {
        let (db, _d) = tmp_db();
        let s1 = db.start_session(None).unwrap();
        let s2 = db.start_session(None).unwrap();
        db.insert_mouse_event(s1, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(s2, "click", Some("right"), 0, 0, Some(true), 0, 0, 2000.0).unwrap();

        let events = db.get_mouse_events(Some(s1), None, None).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].button.as_deref(), Some("left"));
    }

    #[test]
    fn test_mouse_click_count() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        // 3 presses, 2 releases
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(false), 0, 0, 1050.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 2000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(false), 0, 0, 2050.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("right"), 0, 0, Some(true), 0, 0, 3000.0).unwrap();

        assert_eq!(db.get_mouse_click_count(None).unwrap(), 3);
    }

    #[test]
    fn test_mouse_click_count_since() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 5000.0).unwrap();

        assert_eq!(db.get_mouse_click_count(Some(3000.0)).unwrap(), 1);
    }

    #[test]
    fn test_mouse_scroll_total() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "scroll", None, 0, 0, None, 0, -3, 1000.0).unwrap();
        db.insert_mouse_event(sid, "scroll", None, 0, 0, None, 0, 5, 2000.0).unwrap();

        assert_eq!(db.get_mouse_scroll_total(None).unwrap(), 8); // |−3| + |5|
    }

    #[test]
    fn test_mouse_distance() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        // Simple right triangle: (0,0) -> (3,0) -> (3,4)
        db.insert_mouse_event(sid, "move_sample", None, 0, 0, None, 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "move_sample", None, 3, 0, None, 0, 0, 2000.0).unwrap();
        db.insert_mouse_event(sid, "move_sample", None, 3, 4, None, 0, 0, 3000.0).unwrap();

        let dist = db.get_mouse_distance(None).unwrap();
        assert!((dist - 7.0).abs() < 0.01); // 3 + 4
    }

    #[test]
    fn test_mouse_distance_empty() {
        let (db, _d) = tmp_db();
        assert_eq!(db.get_mouse_distance(None).unwrap(), 0.0);
    }

    #[test]
    fn test_mouse_distance_single() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "move_sample", None, 100, 200, None, 0, 0, 1000.0).unwrap();
        assert_eq!(db.get_mouse_distance(None).unwrap(), 0.0);
    }

    #[test]
    fn test_mouse_events_ordering() {
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 3000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 1000.0).unwrap();
        db.insert_mouse_event(sid, "click", Some("left"), 0, 0, Some(true), 0, 0, 2000.0).unwrap();

        let events = db.get_mouse_events(Some(sid), None, None).unwrap();
        let timestamps: Vec<f64> = events.iter().map(|e| e.timestamp_ms).collect();
        let mut sorted = timestamps.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        assert_eq!(timestamps, sorted);
    }

    // -- batch mouse insert ---

    #[test]
    fn test_insert_mouse_events_batch() {
        use crate::capture::events::{MouseEvent, MouseEventType};
        let (db, _d) = tmp_db();
        let sid = db.start_session(None).unwrap();
        let events = vec![
            MouseEvent {
                event_type: MouseEventType::Click,
                x: 100, y: 200,
                button: Some("left".into()), pressed: Some(true),
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: 1000.0, session_id: sid,
            },
            MouseEvent {
                event_type: MouseEventType::Scroll,
                x: 0, y: 0,
                button: None, pressed: None,
                scroll_dx: 0, scroll_dy: -3,
                timestamp_ms: 2000.0, session_id: sid,
            },
            MouseEvent {
                event_type: MouseEventType::MoveSample,
                x: 500, y: 300,
                button: None, pressed: None,
                scroll_dx: 0, scroll_dy: 0,
                timestamp_ms: 3000.0, session_id: sid,
            },
        ];
        db.insert_mouse_events_batch(&events).unwrap();

        let all = db.get_mouse_events(Some(sid), None, None).unwrap();
        assert_eq!(all.len(), 3);
        assert_eq!(all[0].event_type, "click");
        assert_eq!(all[1].event_type, "scroll");
        assert_eq!(all[2].event_type, "move_sample");
    }

    #[test]
    fn test_insert_mouse_events_batch_empty() {
        let (db, _d) = tmp_db();
        db.insert_mouse_events_batch(&[]).unwrap();
        assert!(db.get_mouse_events(None, None, None).unwrap().is_empty());
    }
}
