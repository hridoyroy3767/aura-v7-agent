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

    const ERROR_ALREADY_EXISTS: u32 = 183;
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

    /// Bring the running instance's main window ("AURA", tauri.conf
    /// title) to the foreground. True when a window was found.
    pub fn focus_existing() -> bool {
        let caption = wide("AURA");
        let hwnd = unsafe { FindWindowW(std::ptr::null(), caption.as_ptr()) };
        if hwnd.is_null() {
            return false;
        }
        unsafe {
            if IsIconic(hwnd) != 0 {
                ShowWindow(hwnd, SW_RESTORE);
            } else {
                ShowWindow(hwnd, SW_SHOW);
            }
            SetForegroundWindow(hwnd);
        }
        true
    }

    pub fn show_already_running() {
        let text = wide(
            "AURA is already running. Use the existing window \u{2014} close it before starting another copy.",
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
