//! orbfake – the process orbshacker launches under a game's name.
//!
//! orbshacker copies this exe to e.g. `Win64/TslGame.exe` and appends
//! `MARKER + json + MARKER`. At startup we read that config, show a small
//! countdown window and, when told to, clean our own files up on exit.

#![windows_subsystem = "windows"]

use std::cell::RefCell;
use std::os::windows::process::CommandExt;
use std::process::{Command, Stdio};
use std::{env, fs, mem::zeroed, ptr::null_mut};

use serde_json::Value;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Graphics::Dwm::DwmSetWindowAttribute;
use windows_sys::Win32::Graphics::Gdi::*;
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

const MARKER: &[u8] = b"__ORBSHACKER_BAKED_CONFIG__";

const BG: u32 = 0x111214;
const FG: u32 = 0xe8e8e6;
const MUTED: u32 = 0x7c7f86;
const LINE: u32 = 0x25272b;
const ACCENT: u32 = 0x9fe870;

const TICK: usize = 1;
const CLOSE: usize = 2;

// Same static script as orbshacker/timer.py. Paths arrive via env vars, never
// on the command line, so nothing in a path can be run as code.
const CLEANUP_PS: &str = r#"
Start-Sleep -Seconds 2
foreach ($p in ($env:ORB_FILES -split "`n")) {
  if (-not $p) { continue }
  for ($i = 0; $i -lt 20; $i++) {
    if (-not (Test-Path -LiteralPath $p)) { break }
    try { Remove-Item -LiteralPath $p -Force -ErrorAction Stop; break } catch { Start-Sleep -Milliseconds 500 }
  }
}
foreach ($d in ($env:ORB_DIRS -split "`n")) {
  if ($d -and (Test-Path -LiteralPath $d -PathType Container)) {
    if (-not (Get-ChildItem -LiteralPath $d -Force | Select-Object -First 1)) {
      Remove-Item -LiteralPath $d -Force -ErrorAction SilentlyContinue
    }
  }
}
"#;

struct State {
    label: String,
    total: u32,
    remaining: u32,
    auto_close: bool,
    auto_delete: bool,
    files: Vec<String>,
    dirs: Vec<String>,
    scale: f32,
    f_label: HFONT,
    f_clock: HFONT,
}

thread_local! {
    static STATE: RefCell<Option<State>> = const { RefCell::new(None) };
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}

fn rgb(c: u32) -> u32 {
    // 0xRRGGBB -> COLORREF 0x00BBGGRR
    ((c & 0xff) << 16) | (c & 0xff00) | ((c >> 16) & 0xff)
}

fn baked_config() -> Value {
    let read = || -> Option<Value> {
        let data = fs::read(env::current_exe().ok()?).ok()?;
        let body = data.strip_suffix(MARKER)?;
        let start = body.windows(MARKER.len()).rposition(|w| w == MARKER)? + MARKER.len();
        serde_json::from_slice(&body[start..]).ok()
    };
    read().unwrap_or(Value::Null)
}

fn strings(v: &Value) -> Vec<String> {
    v.as_array()
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

fn base64(data: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for c in data.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            out.push(if i <= c.len() { T[(n >> (18 - 6 * i) & 63) as usize] as char } else { '=' });
        }
    }
    out
}

fn spawn_cleanup(files: &[String], dirs: &[String]) {
    let script: Vec<u8> = CLEANUP_PS.encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
    let _ = Command::new("powershell.exe")
        .args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-WindowStyle", "Hidden", "-EncodedCommand", &base64(&script)])
        .env("ORB_FILES", files.join("\n"))
        .env("ORB_DIRS", dirs.join("\n"))
        // A process's working directory can't be deleted, so don't sit in ours.
        .current_dir(env::var("SystemRoot").unwrap_or_else(|_| "C:\\Windows".into()))
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
        .spawn();
}

unsafe fn font(px: i32, face: &str) -> HFONT {
    let face = wide(face);
    CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, DEFAULT_CHARSET as _, OUT_DEFAULT_PRECIS as _,
                CLIP_DEFAULT_PRECIS as _, CLEARTYPE_QUALITY as _, (DEFAULT_PITCH | FF_DONTCARE) as _,
                face.as_ptr())
}

unsafe fn text(dc: HDC, f: HFONT, color: u32, x: i32, y: i32, s: &str) {
    SelectObject(dc, f);
    SetTextColor(dc, rgb(color));
    let w: Vec<u16> = s.encode_utf16().collect();
    TextOutW(dc, x, y, w.as_ptr(), w.len() as i32);
}

unsafe fn paint(hwnd: HWND, st: &State) {
    let mut ps: PAINTSTRUCT = zeroed();
    let hdc = BeginPaint(hwnd, &mut ps);
    let mut rc: RECT = zeroed();
    GetClientRect(hwnd, &mut rc);
    // Draw off-screen, then copy in one go: no flicker on each tick.
    let dc = CreateCompatibleDC(hdc);
    let bmp = CreateCompatibleBitmap(hdc, rc.right, rc.bottom);
    let old = SelectObject(dc, bmp);
    let fill = |r: &RECT, c: u32| {
        let b = CreateSolidBrush(rgb(c));
        FillRect(dc, r, b);
        DeleteObject(b);
    };
    fill(&rc, BG);
    SetBkMode(dc, TRANSPARENT as _);

    let s = |v: f32| (v * st.scale) as i32;
    let (m, sec) = (st.remaining / 60, st.remaining % 60);
    text(dc, st.f_label, MUTED, s(22.0), s(18.0), &st.label);
    text(dc, st.f_clock, FG, s(20.0), s(38.0), &format!("{m:02}:{sec:02}"));

    let (x0, x1, y) = (s(22.0), rc.right - s(22.0), s(122.0));
    fill(&RECT { left: x0, top: y, right: x1, bottom: y + s(2.0) }, LINE);
    let done = (st.total - st.remaining) as f32 / st.total as f32;
    fill(&RECT { left: x0, top: y, right: x0 + ((x1 - x0) as f32 * done) as i32, bottom: y + s(2.0) }, ACCENT);

    let status = match (st.remaining, st.auto_close) {
        (0, true) => "done",
        (0, false) => "done · still running, close when ready",
        _ => "running",
    };
    text(dc, st.f_label, if st.remaining == 0 { ACCENT } else { MUTED }, s(22.0), s(136.0), status);

    BitBlt(hdc, 0, 0, rc.right, rc.bottom, dc, 0, 0, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(bmp);
    DeleteDC(dc);
    EndPaint(hwnd, &ps);
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    match msg {
        WM_ERASEBKGND => 1,
        WM_PAINT => {
            STATE.with(|s| paint(hwnd, s.borrow().as_ref().unwrap()));
            0
        }
        WM_TIMER if wp == TICK => {
            STATE.with(|s| {
                let mut s = s.borrow_mut();
                let st = s.as_mut().unwrap();
                st.remaining = st.remaining.saturating_sub(1);
                if st.remaining == 0 {
                    KillTimer(hwnd, TICK);
                    if st.auto_close {
                        SetTimer(hwnd, CLOSE, 1500, None);
                    }
                }
            });
            InvalidateRect(hwnd, null_mut(), 0);
            0
        }
        WM_TIMER if wp == CLOSE => {
            DestroyWindow(hwnd);
            0
        }
        WM_DESTROY => {
            STATE.with(|s| {
                if let Some(st) = s.borrow().as_ref() {
                    if st.auto_delete {
                        spawn_cleanup(&st.files, &st.dirs);
                    }
                }
            });
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, wp, lp),
    }
}

fn main() {
    let cfg = baked_config();
    let exe_name = env::current_exe().ok()
        .and_then(|p| p.file_name().map(|n| n.to_string_lossy().into_owned()))
        .unwrap_or_else(|| "Timer".into());
    let minutes = cfg["minutes"].as_u64().unwrap_or(15).clamp(1, 240) as u32;
    let auto_delete = cfg["auto_delete"].as_bool().unwrap_or(false);

    unsafe {
        SetProcessDPIAware();
        let screen = GetDC(null_mut());
        let scale = GetDeviceCaps(screen, LOGPIXELSY as _) as f32 / 96.0;
        ReleaseDC(null_mut(), screen);

        let label = cfg["label"].as_str().map(String::from).unwrap_or(exe_name);
        STATE.with(|s| {
            *s.borrow_mut() = Some(State {
                total: minutes * 60,
                remaining: minutes * 60,
                // Fakes made before auto_close existed closed only when auto_delete was on.
                auto_close: cfg["auto_close"].as_bool().unwrap_or(auto_delete),
                auto_delete,
                files: strings(&cfg["files"]),
                dirs: strings(&cfg["dirs"]),
                scale,
                f_label: font((13.0 * scale) as i32, "Segoe UI"),
                f_clock: font((58.0 * scale) as i32, "Cascadia Mono"),
                label: label.clone(),
            })
        });

        let hinst = GetModuleHandleW(null_mut());
        let class = wide("orbfake");
        let wc = WNDCLASSW {
            lpfnWndProc: Some(wndproc),
            hInstance: hinst,
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            lpszClassName: class.as_ptr(),
            ..zeroed()
        };
        RegisterClassW(&wc);

        let style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
        let mut r = RECT { left: 0, top: 0, right: (360.0 * scale) as i32, bottom: (170.0 * scale) as i32 };
        AdjustWindowRect(&mut r, style, 0);
        let title = wide(&label);
        let hwnd = CreateWindowExW(0, class.as_ptr(), title.as_ptr(), style, CW_USEDEFAULT, CW_USEDEFAULT,
                                   r.right - r.left, r.bottom - r.top, null_mut(), null_mut(), hinst, null_mut());

        // Dark title bar matching the window (Windows 10 2004+ / 11; ignored elsewhere).
        let on: i32 = 1;
        DwmSetWindowAttribute(hwnd, 20, &on as *const _ as _, 4);
        let caption: u32 = rgb(BG);
        DwmSetWindowAttribute(hwnd, 35, &caption as *const _ as _, 4);

        ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        SetTimer(hwnd, TICK, 1000, None);

        let mut msg: MSG = zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn base64_matches_known_values() {
        assert_eq!(super::base64(b""), "");
        assert_eq!(super::base64(b"f"), "Zg==");
        assert_eq!(super::base64(b"fo"), "Zm8=");
        assert_eq!(super::base64(b"foo"), "Zm9v");
        assert_eq!(super::base64(b"foobar"), "Zm9vYmFy");
    }
}
