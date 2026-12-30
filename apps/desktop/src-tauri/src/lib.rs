// The Tauri library entrypoint is used by desktop/mobile targets; keep host setup here.
mod autostart;
mod bridge;
mod pc_control;
mod preferences;
mod provider_credentials;
mod provider_test;
mod ptt;
mod sidecar;
mod transport;
mod voice;

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::Manager;

pub struct AppState {
    pub runtime: Mutex<Option<bridge::RuntimeClient>>,
    pub sidecar: Mutex<sidecar::Supervisor>,
    pub token: String,
}

// v13.26.27 — one AURA process at a time. Two instances meant two voice
// sessions hearing the same room (the "double voice" field report: the
// agent talked over itself). A named session mutex is the whole guard —
// kernel32/user32 via raw FFI, no new crate, so Cargo.lock (and the
// --locked CI build) stays untouched.
#[cfg(windows)]
mod single_instance {
    use std::ffi::{c_int, c_uint, c_void};
    use std::ptr;

    const ERROR_ALREADY_EXISTS: u32 = 183;
    const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    const MB_OK: u32 = 0x0000_0000;
    const MB_ICONINFORMATION: u32 = 0x0000_0040;

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateMutexW(
            mutex_attributes: *const c_void,
            initial_owner: c_int,
            name: *const u16,
        ) -> *mut c_void;
        fn GetLastError() -> c_uint;
        // v13.26.41 — same-executable window lookup (title-independent):
        // the field zombie case (main closed, hidden overlay alive) made
        // the exact-title FindWindow miss every window this exe owns.
        fn GetModuleFileNameW(module: *mut c_void, buffer: *mut u16, size: u32) -> u32;
        fn QueryFullProcessImageNameW(
            process: *mut c_void,
            flags: u32,
            name: *mut u16,
            size: *mut u32,
        ) -> c_int;
        fn OpenProcess(access: u32, inherit_handle: c_int, process_id: u32) -> *mut c_void;
        fn CloseHandle(handle: *mut c_void) -> c_int;
        fn GetCurrentThreadId() -> u32;
    }

    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(
            hwnd: *const c_void,
            text: *const u16,
            caption: *const u16,
            utype: c_uint,
        ) -> c_int;
        // v13.26.36: raise the EXISTING window instead of only telling
        // the user about it (field screenshot: dialog shown, window
        // nowhere to be found — it was in the tray).
        fn FindWindowW(class_name: *const u16, window_name: *const u16) -> *mut c_void;
        fn ShowWindow(hwnd: *mut c_void, cmd_show: c_int) -> c_int;
        fn IsIconic(hwnd: *mut c_void) -> c_int;
        fn SetForegroundWindow(hwnd: *mut c_void) -> c_int;
        fn BringWindowToTop(hwnd: *mut c_void) -> c_int;
        fn GetForegroundWindow() -> *mut c_void;
        fn AttachThreadInput(id_attach: u32, id_attach_to: u32, attach: c_int) -> c_int;
        fn GetWindowThreadProcessId(hwnd: *mut c_void, process_id: *mut u32) -> u32;
        fn IsWindowVisible(hwnd: *mut c_void) -> c_int;
        fn GetWindowTextW(hwnd: *mut c_void, text: *mut u16, max_count: c_int) -> c_int;
        fn EnumWindows(
            callback: extern "system" fn(*mut c_void, isize) -> c_int,
            param: isize,
        ) -> c_int;
    }

    const SW_SHOW: c_int = 5;
    const SW_RESTORE: c_int = 9;

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    /// True when THIS process owns the instance mutex (first launch).
    pub fn acquire() -> bool {
        let name = wide("Local\\AURA-Desktop-SingleInstance-v1");
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, name.as_ptr()) };
        if handle.is_null() || unsafe { GetLastError() } == ERROR_ALREADY_EXISTS {
            false
        } else {
            // Intentionally leaked: the handle must stay open for the
            // process lifetime or the mutex dies with it.
            std::mem::forget(handle);
            true
        }
    }

    fn lower_units(v: &[u16]) -> Vec<u16> {
        v.iter()
            .map(|c| if (65..=90).contains(c) { c + 32 } else { *c })
            .collect()
    }

    fn current_exe_lower() -> Option<Vec<u16>> {
        let mut buf = vec![0u16; 1024];
        let len =
            unsafe { GetModuleFileNameW(ptr::null_mut(), buf.as_mut_ptr(), buf.len() as u32) };
        if len == 0 {
            return None;
        }
        buf.truncate(len as usize);
        Some(lower_units(&buf))
    }

    fn exe_path_of(pid: u32) -> Option<Vec<u16>> {
        unsafe {
            let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if process.is_null() {
                return None;
            }
            let mut buf = vec![0u16; 1024];
            let mut size = buf.len() as u32;
            let ok = QueryFullProcessImageNameW(process, 0, buf.as_mut_ptr(), &mut size);
            CloseHandle(process);
            if ok == 0 {
                return None;
            }
            buf.truncate(size as usize);
            Some(lower_units(&buf))
        }
    }

    fn window_title(hwnd: *mut c_void) -> Vec<u16> {
        let mut buf = vec![0u16; 256];
        let n = unsafe { GetWindowTextW(hwnd, buf.as_mut_ptr(), buf.len() as c_int) };
        if n <= 0 {
            return Vec::new();
        }
        buf.truncate(n as usize);
        buf
    }

    struct EnumState {
        exe_lower: Vec<u16>,
        best_hwnd: *mut c_void,
        best_score: u8,
    }

    extern "system" fn enum_same_exe(hwnd: *mut c_void, param: isize) -> c_int {
        let state = unsafe { &mut *(param as *mut EnumState) };
        let mut pid: u32 = 0;
        unsafe {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
        if pid == 0 {
            return 1;
        }
        let Some(path) = exe_path_of(pid) else {
            return 1;
        };
        if path != state.exe_lower {
            return 1;
        }
        let title = window_title(hwnd);
        let aura: Vec<u16> = "AURA".encode_utf16().collect();
        // v13.26.43: ONLY the main window counts as "found". The .41
        // scoring also treated a visible overlay (score 2) or any hidden
        // titled window (score 1) as success and raised IT — a
        // transparent overlay silently eating every relaunch while the
        // user saw nothing happen. A hidden MAIN window still counts:
        // raise() shows it. Anything else -> no focus -> the dialog,
        // which now says exactly how to clear the stale instance.
        if title == aura {
            state.best_hwnd = hwnd;
            state.best_score = 3;
            return 0;
        }
        1
    }

    /// Show/restore + foreground with the AttachThreadInput assist (the
    /// same trick the Python window manager uses): a process that is
    /// about to exit often loses the plain SetForegroundWindow race.
    fn raise(hwnd: *mut c_void) {
        unsafe {
            if IsIconic(hwnd) != 0 {
                ShowWindow(hwnd, SW_RESTORE);
            } else {
                ShowWindow(hwnd, SW_SHOW);
            }
            let my_tid = GetCurrentThreadId();
            let fg = GetForegroundWindow();
            let fg_tid = if fg.is_null() {
                0
            } else {
                GetWindowThreadProcessId(fg, ptr::null_mut())
            };
            let target_tid = GetWindowThreadProcessId(hwnd, ptr::null_mut());
            let attached_fg =
                fg_tid != 0 && fg_tid != my_tid && AttachThreadInput(my_tid, fg_tid, 1) != 0;
            let attached_target = target_tid != 0
                && target_tid != my_tid
                && AttachThreadInput(my_tid, target_tid, 1) != 0;
            BringWindowToTop(hwnd);
            SetForegroundWindow(hwnd);
            if attached_target {
                AttachThreadInput(my_tid, target_tid, 0);
            }
            if attached_fg {
                AttachThreadInput(my_tid, fg_tid, 0);
            }
        }
    }

    /// Bring the running instance's MAIN window to the foreground.
    /// Fast path: exact title "AURA". Fallback (v13.26.41+): same-
    /// executable EnumWindows, but ONLY a main-titled window counts as
    /// found (v13.26.43) — raising a transparent overlay and reporting
    /// success left the user clicking a desktop icon that silently did
    /// nothing. True only when the main window was found and raised.
    pub fn focus_existing() -> bool {
        let caption = wide("AURA");
        let hwnd = unsafe { FindWindowW(ptr::null(), caption.as_ptr()) };
        if !hwnd.is_null() {
            raise(hwnd);
            return true;
        }
        let Some(exe) = current_exe_lower() else {
            return false;
        };
        let mut state = EnumState {
            exe_lower: exe,
            best_hwnd: ptr::null_mut(),
            best_score: 0,
        };
        unsafe {
            EnumWindows(enum_same_exe, &mut state as *mut EnumState as isize);
        }
        if state.best_hwnd.is_null() {
            return false;
        }
        raise(state.best_hwnd);
        true
    }

    pub fn show_already_running() {
        // v13.26.43: this dialog is the LAST resort (no main window of
        // the running instance could be found — a stale/background
        // instance). Say the actionable thing instead of "use the
        // existing window" when there visibly is none.
        let text = wide(
            "AURA is already running in the background without a visible window. Open Task Manager, end the AURA task there, then start AURA again.",
        );
        let caption = wide("AURA");
        unsafe {
            MessageBoxW(
                std::ptr::null(),
                text.as_ptr(),
                caption.as_ptr(),
                MB_OK | MB_ICONINFORMATION,
            );
        }
    }
}

#[cfg(windows)]
fn ensure_single_instance() -> bool {
    if single_instance::acquire() {
        true
    } else {
        // v13.26.36: raise the existing window; the dialog is only the
        // fallback for when no window can be found (e.g. tray-only).
        if !single_instance::focus_existing() {
            single_instance::show_already_running();
        }
        false
    }
}

#[cfg(not(windows))]
fn ensure_single_instance() -> bool {
    true
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // v13.26.24 — WebView2 hardware acceleration drops alpha compositing
    // on some laptop GPU drivers: the transparent overlay window rendered
    // opaque BLACK over the whole monitor (outline painted, fill black)
    // even with a fully transparent page. Software rendering takes the
    // correct compositing path, and this UI does not need the GPU. The
    // env var is read when the browser environment is first created, so
    // it must be set before the builder runs.
    std::env::set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--disable-gpu");
    // v13.26.27 — second launch: explain and exit before any sidecar,
    // window or voice session can come up beside the first instance.
    if !ensure_single_instance() {
        return;
    }
    let token = sidecar::new_session_token();
    let sup = sidecar::Supervisor::new(token.clone());

    let monitor_shutdown = Arc::new(AtomicBool::new(false));
    let setup_shutdown = Arc::clone(&monitor_shutdown);
    let event_shutdown = Arc::clone(&monitor_shutdown);

    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(AppState {
            runtime: Mutex::new(None),
            sidecar: Mutex::new(sup),
            token,
        })
        .manage(ptt::PttState::default())
        .manage(pc_control::EmergencyState::default())
        .setup(move |app| {
            let handle = app.handle().clone();
            sidecar::spawn_and_supervise(handle.clone())?;
            let stop = Arc::clone(&setup_shutdown);
            std::thread::Builder::new()
                .name("aura-sidecar-monitor".into())
                .spawn(move || {
                    while !stop.load(Ordering::Relaxed) {
                        std::thread::sleep(Duration::from_millis(500));
                        if let Some(state) = handle.try_state::<AppState>() {
                            if let Ok(mut supervisor) = state.sidecar.lock() {
                                supervisor.tick();
                            }
                        }
                    }
                })?;
            Ok(())
        })
        // v13.26.41/.43 — kill the windowless zombie FOR GOOD: closing
        // the main window destroys it, but the overlay windows keep the
        // process (and the instance mutex) alive with NO main window
        // anywhere and no tray to restore from. The .41 first cut kept
        // the app alive when an overlay was visible — field result: a
        // transparent overlay holding the mutex while every relaunch
        // "raised" it silently and the user saw nothing happen at all.
        // Correct semantics with no tray: closing main = quit AURA.
        // Destroy the overlays too; with zero windows left Tauri exits
        // naturally (the proven clean path — no exit() call racing the
        // Destroyed dispatch).
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let tauri::WindowEvent::Destroyed = event {
                    let app = window.app_handle();
                    for label in ["pc-overlay", "companion-overlay"] {
                        if let Some(win) = app.get_webview_window(label) {
                            let _ = win.close();
                        }
                    }
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            bridge::ipc_call,
            bridge::data_folder_path,
            bridge::mark_recording_stop,
            bridge::open_data_folder,
            bridge::open_url,
            bridge::window_control,
            bridge::begin_window_drag,
            bridge::save_provider_config,
            bridge::send_user_command,
            bridge::send_confirm_result,
            bridge::health_probe,
            bridge::cancel_task,
            sidecar::sidecar_status,
            sidecar::sidecar_restart,
            voice::voice_key_status,
            voice::save_gemini_api_key,
            voice::remove_gemini_api_key,
            voice::create_gemini_live_token,
            provider_credentials::provider_key_status,
            provider_credentials::secret_protection_status,
            provider_test::provider_connection_test,
            provider_credentials::save_provider_api_key,
            provider_credentials::remove_provider_api_key,
            preferences::get_default_location,
            preferences::set_default_location,
            autostart::set_launch_at_login,
            pc_control::configure_emergency_shortcut,
            pc_control::pc_overlay_show,
            pc_control::pc_overlay_hide,
            pc_control::pc_overlay_ready,
            ptt::configure_ptt_shortcut,
            ptt::ptt_shortcut_status,
            ptt::set_companion_overlay,
            ptt::companion_overlay_status,
        ])
        .build(tauri::generate_context!())
        .expect("AURA host failed to build")
        .run(move |_app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                event_shutdown.store(true, Ordering::Relaxed);
            }
        });
}
