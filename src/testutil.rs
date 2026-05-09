use rand::Rng;
use rand::SeedableRng;
use rand_chacha::ChaCha8Rng;
use tempfile::TempDir;

use crate::capture::events::{EventType, KeyEvent};
use crate::storage::database::Database;

pub fn tmp_db() -> (Database, TempDir) {
    let dir = TempDir::new().unwrap();
    let db = Database::new(&dir.path().join("test.db")).unwrap();
    (db, dir)
}

pub fn populated_db() -> (Database, TempDir) {
    let (db, dir) = tmp_db();
    let sid = db.start_session(Some("test")).unwrap();
    let text = "the quick brown fox jumps over the lazy dog";

    let mut events = Vec::new();
    let base_time: f64 = 1_000_000.0;
    let mut t = base_time;
    let mut rng = ChaCha8Rng::seed_from_u64(42);

    for (i, ch) in text.chars().enumerate() {
        let key = if ch == ' ' { "space".to_string() } else { ch.to_lowercase().to_string() };
        let code = ch as i32;
        if i > 0 {
            t += rng.gen_range(80.0..200.0);
        }
        events.push(KeyEvent {
            key: key.clone(), key_code: Some(code), event_type: EventType::Press,
            timestamp_ms: t, session_id: sid,
        });
        events.push(KeyEvent {
            key, key_code: Some(code), event_type: EventType::Release,
            timestamp_ms: t + rng.gen_range(30.0..80.0), session_id: sid,
        });
    }

    // Deliberate errors: two 'x' presses
    t += 150.0;
    for _ in 0..2 {
        events.push(KeyEvent { key: "x".into(), key_code: Some(120), event_type: EventType::Press, timestamp_ms: t, session_id: sid });
        t += 50.0;
        events.push(KeyEvent { key: "x".into(), key_code: Some(120), event_type: EventType::Release, timestamp_ms: t, session_id: sid });
        t += 100.0;
    }
    // Two backspaces
    for _ in 0..2 {
        events.push(KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: t, session_id: sid });
        t += 40.0;
        events.push(KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Release, timestamp_ms: t, session_id: sid });
        t += 100.0;
    }

    db.insert_events_batch(&events).unwrap();
    db.end_session(sid).unwrap();
    (db, dir)
}

pub fn large_db() -> (Database, TempDir) {
    let (db, dir) = tmp_db();
    let sid = db.start_session(Some("stress-test")).unwrap();
    let mut rng = ChaCha8Rng::seed_from_u64(123);
    let letters = "abcdefghijklmnopqrstuvwxyz";

    let mut events = Vec::new();
    let mut t: f64 = 1_000_000.0;

    for _ in 0..5000 {
        let idx = rng.gen_range(0..27); // 26 letters + space
        let (key_name, code) = if idx < 26 {
            let ch = letters.as_bytes()[idx] as char;
            (ch.to_string(), ch as i32)
        } else {
            ("space".to_string(), 32)
        };

        t += rng.gen_range(50.0..300.0);
        events.push(KeyEvent {
            key: key_name.clone(), key_code: Some(code), event_type: EventType::Press,
            timestamp_ms: t, session_id: sid,
        });
        events.push(KeyEvent {
            key: key_name, key_code: Some(code), event_type: EventType::Release,
            timestamp_ms: t + rng.gen_range(20.0..60.0), session_id: sid,
        });

        // ~5% backspace
        if rng.gen_range(0..100) < 5 {
            t += rng.gen_range(80.0..200.0);
            events.push(KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: t, session_id: sid });
            events.push(KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Release, timestamp_ms: t + 40.0, session_id: sid });
        }
    }

    db.insert_events_batch(&events).unwrap();
    db.end_session(sid).unwrap();
    (db, dir)
}
