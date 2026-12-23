//! The few Windows calls the app makes itself: the clock, the clipboard and
//! its own memory use. Other systems get harmless stand-ins.

/// Local time as (hours, minutes).
#[cfg(windows)]
pub fn local_time() -> (u16, u16) {
    use windows_sys::Win32::Foundation::SYSTEMTIME;
    use windows_sys::Win32::System::SystemInformation::GetLocalTime;
    // SAFETY: GetLocalTime only writes the struct we hand it.
    let mut t: SYSTEMTIME = unsafe { std::mem::zeroed() };
    unsafe { GetLocalTime(&mut t) };
    (t.wHour, t.wMinute)
}

#[cfg(not(windows))]
pub fn local_time() -> (u16, u16) {
    let s = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    (((s / 3600) % 24) as u16, ((s / 60) % 60) as u16)
}

/// The text on the clipboard (Ctrl+V into a field).
#[cfg(windows)]
pub fn clipboard_text() -> Option<String> {
    use windows_sys::Win32::System::DataExchange::{CloseClipboard, GetClipboardData, OpenClipboard};
    use windows_sys::Win32::System::Memory::{GlobalLock, GlobalUnlock};
    const CF_UNICODETEXT: u32 = 13;
    // SAFETY: the clipboard is opened and closed here; the locked memory is
    // read only up to its terminating zero and unlocked before closing.
    unsafe {
        if OpenClipboard(0) == 0 {
            return None;
        }
        let mut out = None;
        let h = GetClipboardData(CF_UNICODETEXT);
        if h != 0 {
            let p = GlobalLock(h as _) as *const u16;
            if !p.is_null() {
                let mut n = 0usize;
                while *p.add(n) != 0 && n < 1 << 20 {
                    n += 1;
                }
                out = Some(String::from_utf16_lossy(std::slice::from_raw_parts(p, n)));
                GlobalUnlock(h as _);
            }
        }
        CloseClipboard();
        out
    }
}

#[cfg(not(windows))]
pub fn clipboard_text() -> Option<String> {
    None
}

/// This process's memory: (working set, private bytes), in MB.
#[cfg(windows)]
pub fn memory_mb() -> (f32, f32) {
    use windows_sys::Win32::System::ProcessStatus::{K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS};
    use windows_sys::Win32::System::Threading::GetCurrentProcess;
    // SAFETY: the counters struct is ours and its size is passed along.
    unsafe {
        let mut c: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
        c.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        if K32GetProcessMemoryInfo(GetCurrentProcess(), &mut c, c.cb) == 0 {
            return (0.0, 0.0);
        }
        (c.WorkingSetSize as f32 / 1_048_576.0, c.PagefileUsage as f32 / 1_048_576.0)
    }
}

#[cfg(not(windows))]
pub fn memory_mb() -> (f32, f32) {
    (0.0, 0.0)
}
