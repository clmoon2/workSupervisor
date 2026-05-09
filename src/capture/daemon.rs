//! Daemon management -- start/stop/status for the capture process.
//!
//! The daemon is a child process running the same binary with an internal
//! `_capture-daemon` subcommand.  PID and metadata are stored in
//! `~/keylogger/data/daemon.pid` and `daemon.json`.

use std::path::{Path, PathBuf};
#[cfg(feature = "capture")]
use std::process::Command;

use anyhow::Result;

#[derive(Debug, Clone)]
pub struct DaemonStatus {
    pub running: bool,
    pub pid: Option<u32>,
    pub db_path: Option<String>,
    pub started_at: Option<f64>,
    pub uptime_seconds: Option<f64>,
}

pub fn is_wsl() -> bool {
    match std::fs::read_to_string("/proc/version") {
        Ok(content) => content.to_lowercase().contains("microsoft"),
        Err(_) => false,
    }
}

fn data_dir() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join("keylogger").join("data")
}

fn pid_file() -> PathBuf {
    data_dir().join("daemon.pid")
}

fn info_file() -> PathBuf {
    data_dir().join("daemon.json")
}

fn pid_alive(pid: u32) -> bool {
    // Check via /proc on Linux/WSL
    Path::new(&format!("/proc/{}", pid)).exists()
}

/// Start the capture daemon as a background process.
/// Returns the new status.
#[cfg(feature = "capture")]
pub fn start(db_path: &Path) -> Result<DaemonStatus> {
    let status = get_status();
    if status.running {
        return Ok(status);
    }

    let dir = data_dir();
    std::fs::create_dir_all(&dir)?;

    // Find our own binary
    let exe = std::env::current_exe()?;

    let child = Command::new(&exe)
        .arg("--db")
        .arg(db_path.as_os_str())
        .arg("_capture-daemon")
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .stdin(std::process::Stdio::null())
        .spawn()?;

    let pid = child.id();
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs_f64();

    std::fs::write(pid_file(), pid.to_string())?;
    let info = serde_json::json!({
        "pid": pid,
        "db_path": db_path.to_string_lossy(),
        "started_at": now,
    });
    std::fs::write(info_file(), info.to_string())?;

    // Give it a moment to start
    std::thread::sleep(std::time::Duration::from_millis(300));

    Ok(get_status())
}

/// Stub when capture feature is not enabled.
#[cfg(not(feature = "capture"))]
pub fn start(_db_path: &Path) -> Result<DaemonStatus> {
    anyhow::bail!("Capture not available in this build. Rebuild with: cargo build --features capture\nOn WSL2, use the Python capture: keylog capture")
}

/// Stop the capture daemon. Returns true if it was running.
pub fn stop() -> bool {
    let pf = pid_file();
    if !pf.exists() {
        return false;
    }

    let pid_str = match std::fs::read_to_string(&pf) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let pid: u32 = match pid_str.trim().parse() {
        Ok(p) => p,
        Err(_) => return false,
    };

    // Send SIGTERM
    #[cfg(unix)]
    {
        unsafe {
            libc::kill(pid as i32, libc::SIGTERM);
        }
        // Wait for clean shutdown
        for _ in 0..20 {
            std::thread::sleep(std::time::Duration::from_millis(100));
            if !pid_alive(pid) {
                break;
            }
        }
        if pid_alive(pid) {
            unsafe {
                libc::kill(pid as i32, libc::SIGKILL);
            }
        }
    }

    #[cfg(not(unix))]
    {
        // On Windows, use taskkill
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/F"])
            .output();
    }

    let _ = std::fs::remove_file(pid_file());
    let _ = std::fs::remove_file(info_file());
    true
}

pub fn get_status() -> DaemonStatus {
    get_status_with_paths(&pid_file(), &info_file())
}

pub fn get_status_with_paths(pid_path: &Path, info_path: &Path) -> DaemonStatus {
    let pid_str = match std::fs::read_to_string(pid_path) {
        Ok(s) => s,
        Err(_) => return DaemonStatus { running: false, pid: None, db_path: None, started_at: None, uptime_seconds: None },
    };

    let pid: u32 = match pid_str.trim().parse() {
        Ok(p) => p,
        Err(_) => return DaemonStatus { running: false, pid: None, db_path: None, started_at: None, uptime_seconds: None },
    };

    if !pid_alive(pid) {
        let _ = std::fs::remove_file(pid_path);
        let _ = std::fs::remove_file(info_path);
        return DaemonStatus { running: false, pid: None, db_path: None, started_at: None, uptime_seconds: None };
    }

    let info: serde_json::Value = info_path
        .exists()
        .then(|| std::fs::read_to_string(info_path).ok())
        .flatten()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default();

    let started = info.get("started_at").and_then(|v| v.as_f64());
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64();
    let uptime = started.map(|s| now - s);

    DaemonStatus {
        running: true,
        pid: Some(pid),
        db_path: info.get("db_path").and_then(|v| v.as_str()).map(String::from),
        started_at: started,
        uptime_seconds: uptime,
    }
}

/// The actual capture loop -- called when the binary is invoked with `_capture-daemon`.
#[cfg(feature = "capture")]
pub fn capture_main(db_path: &Path) -> Result<()> {
    use crate::capture::listener::KeystrokeListener;
    use crate::storage::database::Database;

    let db = Database::new(db_path)?;
    let session_id = db.start_session(Some("capture"))?;
    let listener = KeystrokeListener::new(db, session_id);

    // Set up signal handling
    let running = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(true));
    let r = running.clone();

    ctrlc::set_handler(move || {
        r.store(false, std::sync::atomic::Ordering::SeqCst);
    })?;

    listener.start()?;

    // Block until signal
    while running.load(std::sync::atomic::Ordering::SeqCst) {
        std::thread::sleep(std::time::Duration::from_secs(1));
    }

    listener.stop();

    // End the session -- need to access the DB through the listener's Arc
    // The listener's flush thread has already done its final drain at this point.
    // We need a fresh DB connection to end the session since the listener owns the original.
    let db2 = Database::new(db_path)?;
    db2.end_session(session_id)?;

    Ok(())
}

/// Stub when capture feature is not enabled.
#[cfg(not(feature = "capture"))]
pub fn capture_main(_db_path: &Path) -> Result<()> {
    anyhow::bail!("Capture not available. Rebuild with: cargo build --features capture\nOn WSL2, use the Python capture: keylog capture")
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn test_is_wsl() {
        // Just verify it returns a bool without panicking
        let _ = is_wsl();
    }

    #[test]
    fn test_status_not_running() {
        let dir = TempDir::new().unwrap();
        let pid_path = dir.path().join("no.pid");
        let info_path = dir.path().join("no.json");
        let status = get_status_with_paths(&pid_path, &info_path);
        assert!(!status.running);
        assert!(status.pid.is_none());
    }

    #[test]
    fn test_status_stale_pid() {
        let dir = TempDir::new().unwrap();
        let pid_path = dir.path().join("daemon.pid");
        let info_path = dir.path().join("daemon.json");
        std::fs::write(&pid_path, "99999999").unwrap(); // very unlikely real PID
        let status = get_status_with_paths(&pid_path, &info_path);
        assert!(!status.running);
        assert!(!pid_path.exists()); // should be cleaned up
    }

    #[test]
    fn test_daemon_status_dataclass() {
        let status = DaemonStatus {
            running: true, pid: Some(1234), db_path: Some("/tmp/test.db".into()),
            started_at: Some(1000.0), uptime_seconds: Some(60.0),
        };
        assert!(status.running);
        assert_eq!(status.pid, Some(1234));
    }

    #[test]
    fn test_pid_alive_nonexistent() {
        // A PID that almost certainly doesn't exist
        assert!(!pid_alive(99999999));
    }
}
