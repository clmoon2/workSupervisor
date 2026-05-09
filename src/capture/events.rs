use std::collections::HashSet;
use std::sync::LazyLock;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum EventType {
    Press,
    Release,
}

impl EventType {
    pub fn as_str(&self) -> &'static str {
        match self {
            EventType::Press => "press",
            EventType::Release => "release",
        }
    }

    pub fn from_str(s: &str) -> Option<Self> {
        match s {
            "press" => Some(EventType::Press),
            "release" => Some(EventType::Release),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct KeyEvent {
    pub key: String,
    pub key_code: Option<i32>,
    pub event_type: EventType,
    pub timestamp_ms: f64,
    pub session_id: i64,
}

impl KeyEvent {
    pub fn now_ms() -> f64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_secs_f64()
            * 1000.0
    }

    pub fn is_press(&self) -> bool {
        self.event_type == EventType::Press
    }

    pub fn is_release(&self) -> bool {
        self.event_type == EventType::Release
    }

    pub fn is_modifier(&self) -> bool {
        MODIFIER_KEYS.contains(self.key.as_str())
    }

    pub fn is_backspace(&self) -> bool {
        self.key == "backspace"
    }

    pub fn is_printable(&self) -> bool {
        !MODIFIER_KEYS.contains(self.key.as_str()) && !SPECIAL_KEYS.contains(self.key.as_str())
    }
}

pub static MODIFIER_KEYS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    [
        "shift", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r",
        "cmd", "cmd_r", "caps_lock", "num_lock", "scroll_lock",
    ]
    .into_iter()
    .collect()
});

// -- Mouse events ---

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum MouseEventType {
    Click,
    Scroll,
    MoveSample,
}

impl MouseEventType {
    pub fn as_str(&self) -> &'static str {
        match self {
            MouseEventType::Click => "click",
            MouseEventType::Scroll => "scroll",
            MouseEventType::MoveSample => "move_sample",
        }
    }

    pub fn from_str(s: &str) -> Option<Self> {
        match s {
            "click" => Some(MouseEventType::Click),
            "scroll" => Some(MouseEventType::Scroll),
            "move_sample" => Some(MouseEventType::MoveSample),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct MouseEvent {
    pub event_type: MouseEventType,
    pub x: i64,
    pub y: i64,
    pub button: Option<String>,
    pub pressed: Option<bool>,
    pub scroll_dx: i64,
    pub scroll_dy: i64,
    pub timestamp_ms: f64,
    pub session_id: i64,
}

impl MouseEvent {
    pub fn now_ms() -> f64 {
        KeyEvent::now_ms()
    }
}

pub static SPECIAL_KEYS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    [
        "space", "enter", "backspace", "tab", "escape",
        "up", "down", "left", "right",
        "home", "end", "page_up", "page_down",
        "insert", "delete",
        "f1", "f2", "f3", "f4", "f5", "f6",
        "f7", "f8", "f9", "f10", "f11", "f12",
    ]
    .into_iter()
    .collect()
});

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_creation() {
        let ev = KeyEvent {
            key: "a".into(),
            key_code: Some(65),
            event_type: EventType::Press,
            timestamp_ms: 1000.0,
            session_id: 1,
        };
        assert_eq!(ev.key, "a");
        assert_eq!(ev.key_code, Some(65));
        assert_eq!(ev.event_type, EventType::Press);
        assert_eq!(ev.timestamp_ms, 1000.0);
        assert_eq!(ev.session_id, 1);
    }

    #[test]
    fn test_is_press() {
        let press = KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
        let release = KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Release, timestamp_ms: 0.0, session_id: 0 };
        assert!(press.is_press());
        assert!(!press.is_release());
        assert!(release.is_release());
        assert!(!release.is_press());
    }

    #[test]
    fn test_is_modifier() {
        for mod_key in &["shift", "ctrl_l", "alt_r", "cmd", "caps_lock"] {
            let ev = KeyEvent { key: mod_key.to_string(), key_code: None, event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
            assert!(ev.is_modifier(), "{} should be modifier", mod_key);
        }
        let ev = KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
        assert!(!ev.is_modifier());
    }

    #[test]
    fn test_is_backspace() {
        let bs = KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
        assert!(bs.is_backspace());
        let a = KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
        assert!(!a.is_backspace());
    }

    #[test]
    fn test_is_printable() {
        assert!(KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 }.is_printable());
        assert!(!KeyEvent { key: "shift".into(), key_code: None, event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 }.is_printable());
        assert!(!KeyEvent { key: "escape".into(), key_code: None, event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 }.is_printable());
        assert!(!KeyEvent { key: "backspace".into(), key_code: Some(8), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 }.is_printable());
    }

    #[test]
    fn test_now_ms() {
        let ts = KeyEvent::now_ms();
        assert!(ts > 0.0);
    }

    #[test]
    fn test_default_session_id() {
        let ev = KeyEvent { key: "a".into(), key_code: Some(65), event_type: EventType::Press, timestamp_ms: 0.0, session_id: 0 };
        assert_eq!(ev.session_id, 0);
    }

    #[test]
    fn test_modifier_keys_complete() {
        for key in &["shift", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r", "cmd", "cmd_r", "caps_lock", "num_lock", "scroll_lock"] {
            assert!(MODIFIER_KEYS.contains(key), "{} missing from MODIFIER_KEYS", key);
        }
    }

    #[test]
    fn test_special_keys_complete() {
        for key in &["space", "enter", "backspace", "tab", "escape"] {
            assert!(SPECIAL_KEYS.contains(key), "{} missing from SPECIAL_KEYS", key);
        }
    }

    #[test]
    fn test_event_type_str() {
        assert_eq!(EventType::Press.as_str(), "press");
        assert_eq!(EventType::Release.as_str(), "release");
        assert_eq!(EventType::from_str("press"), Some(EventType::Press));
        assert_eq!(EventType::from_str("release"), Some(EventType::Release));
        assert_eq!(EventType::from_str("unknown"), None);
    }

    // -- MouseEvent tests ---

    #[test]
    fn test_mouse_event_creation() {
        let ev = MouseEvent {
            event_type: MouseEventType::Click,
            x: 100, y: 200,
            button: Some("left".into()),
            pressed: Some(true),
            scroll_dx: 0, scroll_dy: 0,
            timestamp_ms: 1000.0,
            session_id: 1,
        };
        assert_eq!(ev.event_type, MouseEventType::Click);
        assert_eq!(ev.x, 100);
        assert_eq!(ev.button.as_deref(), Some("left"));
        assert_eq!(ev.pressed, Some(true));
    }

    #[test]
    fn test_mouse_scroll_event() {
        let ev = MouseEvent {
            event_type: MouseEventType::Scroll,
            x: 0, y: 0,
            button: None, pressed: None,
            scroll_dx: 0, scroll_dy: -3,
            timestamp_ms: 1000.0,
            session_id: 0,
        };
        assert_eq!(ev.scroll_dy, -3);
    }

    #[test]
    fn test_mouse_move_sample() {
        let ev = MouseEvent {
            event_type: MouseEventType::MoveSample,
            x: 500, y: 300,
            button: None, pressed: None,
            scroll_dx: 0, scroll_dy: 0,
            timestamp_ms: 1000.0,
            session_id: 0,
        };
        assert!(ev.button.is_none());
        assert!(ev.pressed.is_none());
    }

    #[test]
    fn test_mouse_now_ms() {
        let ts = MouseEvent::now_ms();
        assert!(ts > 0.0);
    }

    #[test]
    fn test_mouse_event_type_str() {
        assert_eq!(MouseEventType::Click.as_str(), "click");
        assert_eq!(MouseEventType::Scroll.as_str(), "scroll");
        assert_eq!(MouseEventType::MoveSample.as_str(), "move_sample");
        assert_eq!(MouseEventType::from_str("click"), Some(MouseEventType::Click));
        assert_eq!(MouseEventType::from_str("scroll"), Some(MouseEventType::Scroll));
        assert_eq!(MouseEventType::from_str("move_sample"), Some(MouseEventType::MoveSample));
        assert_eq!(MouseEventType::from_str("unknown"), None);
    }
}
