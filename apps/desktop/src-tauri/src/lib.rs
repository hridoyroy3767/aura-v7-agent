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
