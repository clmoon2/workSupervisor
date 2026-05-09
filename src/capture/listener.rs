//! Keystroke and mouse event capture using rdev.
//!
//! Mirrors the Python `KeystrokeListener` -- captures keyboard presses/releases,
//! mouse clicks, scrolls, and sampled movement.  Events are queued and
//! periodically flushed to the database in a background thread.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use anyhow::Result;
use rdev::{self, Button, EventType as RdevEventType, Key};

use crate::capture::events::{EventType, KeyEvent, MouseEvent, MouseEventType};
use crate::capture::window::get_active_window;
use crate::storage::database::Database;

/// Map rdev Key to a lowercase string name matching the Python key names.
fn key_to_string(key: Key) -> String {
    match key {
        Key::Alt => "alt_l".into(),
        Key::AltGr => "alt_r".into(),
        Key::Backspace => "backspace".into(),
        Key::CapsLock => "caps_lock".into(),
        Key::ControlLeft => "ctrl_l".into(),
        Key::ControlRight => "ctrl_r".into(),
        Key::Delete => "delete".into(),
        Key::DownArrow => "down".into(),
        Key::End => "end".into(),
        Key::Escape => "escape".into(),
        Key::F1 => "f1".into(),
        Key::F2 => "f2".into(),
        Key::F3 => "f3".into(),
        Key::F4 => "f4".into(),
        Key::F5 => "f5".into(),
        Key::F6 => "f6".into(),
        Key::F7 => "f7".into(),
        Key::F8 => "f8".into(),
        Key::F9 => "f9".into(),
        Key::F10 => "f10".into(),
        Key::F11 => "f11".into(),
        Key::F12 => "f12".into(),
        Key::Home => "home".into(),
        Key::LeftArrow => "left".into(),
        Key::MetaLeft => "cmd".into(),
        Key::MetaRight => "cmd_r".into(),
        Key::PageDown => "page_down".into(),
        Key::PageUp => "page_up".into(),
        Key::Return => "enter".into(),
        Key::RightArrow => "right".into(),
        Key::ShiftLeft => "shift".into(),
        Key::ShiftRight => "shift_r".into(),
        Key::Space => "space".into(),
        Key::Tab => "tab".into(),
        Key::UpArrow => "up".into(),
        Key::Insert => "insert".into(),
        Key::NumLock => "num_lock".into(),
        Key::ScrollLock => "scroll_lock".into(),
        Key::Unknown(code) => format!("<{}>", code),
        other => format!("{:?}", other).to_lowercase(),
    }
}

fn button_to_string(btn: Button) -> String {
    match btn {
        Button::Left => "left".into(),
        Button::Right => "right".into(),
        Button::Middle => "middle".into(),
        Button::Unknown(n) => format!("button{}", n),
    }
}

pub struct KeystrokeListener {
    db: Arc<Mutex<Database>>,
    session_id: i64,
    flush_interval: Duration,
    running: Arc<AtomicBool>,
    key_queue: Arc<Mutex<Vec<KeyEvent>>>,
    mouse_queue: Arc<Mutex<Vec<MouseEvent>>>,
    count: Arc<Mutex<usize>>,
    current_window_id: Arc<Mutex<Option<i64>>>,
    current_window_name: Arc<Mutex<Option<(String, String)>>>, // (title, process_name)
    last_mouse_sample_ms: Arc<Mutex<f64>>,
}

impl KeystrokeListener {
    pub fn new(db: Database, session_id: i64) -> Self {
        Self {
            db: Arc::new(Mutex::new(db)),
            session_id,
            flush_interval: Duration::from_secs(1),
            running: Arc::new(AtomicBool::new(false)),
            key_queue: Arc::new(Mutex::new(Vec::new())),
            mouse_queue: Arc::new(Mutex::new(Vec::new())),
            count: Arc::new(Mutex::new(0)),
            current_window_id: Arc::new(Mutex::new(None)),
            current_window_name: Arc::new(Mutex::new(None)),
            last_mouse_sample_ms: Arc::new(Mutex::new(0.0)),
        }
    }

    pub fn start(&self) -> Result<()> {
        self.running.store(true, Ordering::SeqCst);

        // Spawn the flush thread
        let running = self.running.clone();
        let db = self.db.clone();
        let key_queue = self.key_queue.clone();
        let mouse_queue = self.mouse_queue.clone();
        let count = self.count.clone();
        let session_id = self.session_id;
        let flush_interval = self.flush_interval;
        let current_window_id = self.current_window_id.clone();
        let current_window_name = self.current_window_name.clone();

        thread::spawn(move || {
            while running.load(Ordering::SeqCst) {
                thread::sleep(flush_interval);

                // Poll active window
                poll_active_window(
                    &db,
                    session_id,
                    &current_window_id,
                    &current_window_name,
                );

                // Flush key events
                let batch: Vec<KeyEvent> = {
                    let mut q = key_queue.lock().unwrap();
                    q.drain(..).collect()
                };
                if !batch.is_empty() {
                    let len = batch.len();
                    if let Ok(d) = db.lock() {
                        let _ = d.insert_events_batch(&batch);
                    }
                    *count.lock().unwrap() += len;
                }

                // Flush mouse events
                let mouse_batch: Vec<MouseEvent> = {
                    let mut q = mouse_queue.lock().unwrap();
                    q.drain(..).collect()
                };
                if !mouse_batch.is_empty() {
                    if let Ok(d) = db.lock() {
                        let _ = d.insert_mouse_events_batch(&mouse_batch);
                    }
                }
            }

            // Final flush on shutdown
            if let Some(wid) = *current_window_id.lock().unwrap() {
                if let Ok(d) = db.lock() {
                    let _ = d.end_window_activity(wid, KeyEvent::now_ms());
                }
            }
            let batch: Vec<KeyEvent> = key_queue.lock().unwrap().drain(..).collect();
            if !batch.is_empty() {
                let len = batch.len();
                if let Ok(d) = db.lock() {
                    let _ = d.insert_events_batch(&batch);
                }
                *count.lock().unwrap() += len;
            }
            let mouse_batch: Vec<MouseEvent> = mouse_queue.lock().unwrap().drain(..).collect();
            if !mouse_batch.is_empty() {
                if let Ok(d) = db.lock() {
                    let _ = d.insert_mouse_events_batch(&mouse_batch);
                }
            }
        });

        // Spawn the rdev listener in a thread
        let running2 = self.running.clone();
        let key_queue2 = self.key_queue.clone();
        let mouse_queue2 = self.mouse_queue.clone();
        let last_mouse_sample = self.last_mouse_sample_ms.clone();
        let sid = self.session_id;

        thread::spawn(move || {
            let callback = move |event: rdev::Event| {
                if !running2.load(Ordering::SeqCst) {
                    return;
                }
                let ts = KeyEvent::now_ms();
                match event.event_type {
                    RdevEventType::KeyPress(key) => {
                        let name = key_to_string(key);
                        key_queue2.lock().unwrap().push(KeyEvent {
                            key: name,
                            key_code: None,
                            event_type: EventType::Press,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                    RdevEventType::KeyRelease(key) => {
                        let name = key_to_string(key);
                        key_queue2.lock().unwrap().push(KeyEvent {
                            key: name,
                            key_code: None,
                            event_type: EventType::Release,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                    RdevEventType::ButtonPress(btn) => {
                        let (x, y) = event_position(&event);
                        mouse_queue2.lock().unwrap().push(MouseEvent {
                            event_type: MouseEventType::Click,
                            x, y,
                            button: Some(button_to_string(btn)),
                            pressed: Some(true),
                            scroll_dx: 0, scroll_dy: 0,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                    RdevEventType::ButtonRelease(btn) => {
                        let (x, y) = event_position(&event);
                        mouse_queue2.lock().unwrap().push(MouseEvent {
                            event_type: MouseEventType::Click,
                            x, y,
                            button: Some(button_to_string(btn)),
                            pressed: Some(false),
                            scroll_dx: 0, scroll_dy: 0,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                    RdevEventType::Wheel { delta_x, delta_y } => {
                        let (x, y) = event_position(&event);
                        mouse_queue2.lock().unwrap().push(MouseEvent {
                            event_type: MouseEventType::Scroll,
                            x, y,
                            button: None, pressed: None,
                            scroll_dx: delta_x as i64,
                            scroll_dy: delta_y as i64,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                    RdevEventType::MouseMove { x: mx, y: my } => {
                        // Sample at most once per second
                        let mut last = last_mouse_sample.lock().unwrap();
                        if ts - *last < 1000.0 {
                            return;
                        }
                        *last = ts;
                        drop(last);
                        mouse_queue2.lock().unwrap().push(MouseEvent {
                            event_type: MouseEventType::MoveSample,
                            x: mx as i64, y: my as i64,
                            button: None, pressed: None,
                            scroll_dx: 0, scroll_dy: 0,
                            timestamp_ms: ts,
                            session_id: sid,
                        });
                    }
                }
            };
            // rdev::listen blocks forever; errors if it can't grab input
            if let Err(e) = rdev::listen(callback) {
                eprintln!("rdev listen error: {:?}", e);
            }
        });

        Ok(())
    }

    pub fn stop(&self) {
        self.running.store(false, Ordering::SeqCst);
        // Give the flush thread time to do its final drain
        thread::sleep(Duration::from_millis(200));
    }

    pub fn keystroke_count(&self) -> usize {
        *self.count.lock().unwrap()
    }
}

fn event_position(event: &rdev::Event) -> (i64, i64) {
    // rdev doesn't always populate position for button events on all platforms,
    // but the Event struct has name/time. We fall back to (0,0).
    // On most platforms, button/wheel events carry the position in the event coords.
    (0, 0)
}

fn poll_active_window(
    db: &Arc<Mutex<Database>>,
    session_id: i64,
    current_window_id: &Arc<Mutex<Option<i64>>>,
    current_window_name: &Arc<Mutex<Option<(String, String)>>>,
) {
    let info = match get_active_window() {
        Some(i) => i,
        None => return,
    };

    let now_ms = KeyEvent::now_ms();
    let mut name_lock = current_window_name.lock().unwrap();
    let changed = match name_lock.as_ref() {
        Some((title, process)) => *title != info.title || *process != info.process_name,
        None => true,
    };

    if !changed {
        return;
    }

    let mut wid_lock = current_window_id.lock().unwrap();

    // Close previous window activity
    if let Some(wid) = *wid_lock {
        if let Ok(d) = db.lock() {
            let _ = d.end_window_activity(wid, now_ms);
        }
    }

    // Open new window activity
    if let Ok(d) = db.lock() {
        match d.insert_window_activity(session_id, &info.title, &info.process_name, now_ms) {
            Ok(new_wid) => {
                *wid_lock = Some(new_wid);
                *name_lock = Some((info.title, info.process_name));
            }
            Err(_) => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_key_to_string_letters() {
        // rdev keys that map to single characters
        assert_eq!(key_to_string(Key::Space), "space");
        assert_eq!(key_to_string(Key::Return), "enter");
        assert_eq!(key_to_string(Key::Backspace), "backspace");
        assert_eq!(key_to_string(Key::Tab), "tab");
        assert_eq!(key_to_string(Key::Escape), "escape");
    }

    #[test]
    fn test_key_to_string_modifiers() {
        assert_eq!(key_to_string(Key::ShiftLeft), "shift");
        assert_eq!(key_to_string(Key::ShiftRight), "shift_r");
        assert_eq!(key_to_string(Key::ControlLeft), "ctrl_l");
        assert_eq!(key_to_string(Key::ControlRight), "ctrl_r");
        assert_eq!(key_to_string(Key::Alt), "alt_l");
        assert_eq!(key_to_string(Key::AltGr), "alt_r");
        assert_eq!(key_to_string(Key::MetaLeft), "cmd");
        assert_eq!(key_to_string(Key::MetaRight), "cmd_r");
        assert_eq!(key_to_string(Key::CapsLock), "caps_lock");
        assert_eq!(key_to_string(Key::NumLock), "num_lock");
        assert_eq!(key_to_string(Key::ScrollLock), "scroll_lock");
    }

    #[test]
    fn test_key_to_string_arrows() {
        assert_eq!(key_to_string(Key::UpArrow), "up");
        assert_eq!(key_to_string(Key::DownArrow), "down");
        assert_eq!(key_to_string(Key::LeftArrow), "left");
        assert_eq!(key_to_string(Key::RightArrow), "right");
    }

    #[test]
    fn test_key_to_string_fkeys() {
        assert_eq!(key_to_string(Key::F1), "f1");
        assert_eq!(key_to_string(Key::F12), "f12");
    }

    #[test]
    fn test_key_to_string_unknown() {
        assert_eq!(key_to_string(Key::Unknown(999)), "<999>");
    }

    #[test]
    fn test_button_to_string() {
        assert_eq!(button_to_string(Button::Left), "left");
        assert_eq!(button_to_string(Button::Right), "right");
        assert_eq!(button_to_string(Button::Middle), "middle");
        assert_eq!(button_to_string(Button::Unknown(4)), "button4");
    }
}
