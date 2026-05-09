//! Active window detection.
//!
//! On Windows, uses the Win32 API to get the foreground window title and
//! process name.  On Linux/WSL (where pynput-style capture runs through
//! Windows Python), this returns `None` -- the Python side handles it.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WindowInfo {
    pub title: String,
    pub process_name: String,
    pub pid: u32,
}

/// Return info about the current foreground window, or `None` when
/// detection is unavailable (Linux, WSL, or on error).
#[cfg(target_os = "windows")]
pub fn get_active_window() -> Option<WindowInfo> {
    use std::ffi::OsString;
    use std::os::windows::ffi::OsStringExt;
    use windows::Win32::Foundation::{CloseHandle, HWND};
    use windows::Win32::System::Threading::{
        OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_FORMAT,
        PROCESS_QUERY_LIMITED_INFORMATION,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetWindowTextLengthW, GetWindowTextW,
        GetWindowThreadProcessId,
    };

    unsafe {
        let hwnd: HWND = GetForegroundWindow();
        if hwnd.0.is_null() {
            return None;
        }

        // Window title
        let len = GetWindowTextLengthW(hwnd);
        let mut buf = vec![0u16; (len + 1) as usize];
        GetWindowTextW(hwnd, &mut buf);
        let title = OsString::from_wide(&buf)
            .to_string_lossy()
            .trim_end_matches('\0')
            .to_string();

        // PID
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(hwnd, Some(&mut pid));

        // Process name
        let process_name = match OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) {
            Ok(handle) => {
                let mut name_buf = vec![0u16; 1024];
                let mut size = name_buf.len() as u32;
                let ok = QueryFullProcessImageNameW(
                    handle,
                    PROCESS_NAME_FORMAT(0),
                    windows::core::PWSTR(name_buf.as_mut_ptr()),
                    &mut size,
                );
                let _ = CloseHandle(handle);
                if ok.is_ok() {
                    let path = OsString::from_wide(&name_buf[..size as usize])
                        .to_string_lossy()
                        .to_string();
                    path.rsplit('\\').next().unwrap_or("").to_lowercase()
                } else {
                    String::new()
                }
            }
            Err(_) => String::new(),
        };

        Some(WindowInfo { title, process_name, pid })
    }
}

#[cfg(not(target_os = "windows"))]
pub fn get_active_window() -> Option<WindowInfo> {
    // Active window detection not available on this platform.
    // On WSL2, the Python capture process (running via python.exe) handles it.
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_window_info_struct() {
        let info = WindowInfo {
            title: "Test Window".into(),
            process_name: "test.exe".into(),
            pid: 1234,
        };
        assert_eq!(info.title, "Test Window");
        assert_eq!(info.process_name, "test.exe");
        assert_eq!(info.pid, 1234);
    }

    #[test]
    fn test_get_active_window_no_panic() {
        // On Linux/WSL this returns None; on Windows it returns Some.
        // Either way it shouldn't panic.
        let _result = get_active_window();
    }

    #[cfg(not(target_os = "windows"))]
    #[test]
    fn test_returns_none_on_non_windows() {
        assert!(get_active_window().is_none());
    }
}
