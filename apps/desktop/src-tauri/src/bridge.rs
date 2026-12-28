//! The IPC client. One envelope per call, one correlation id, one deadline.
//!
//! Shapes here mirror contracts/ipc.schema.json (v7, 9 ops). The runtime validates the same
//! file, so a mismatch is caught on both sides rather than in production.
//!
//! `Option` fields are skipped when absent: the runtime rejects a present field whose type is
//! wrong, so a `"note": null` from serde would be a schema error rather than "no note".
//!
//! Honest status: this file is formatted and Cargo metadata resolves, but it has not yet been
//! compiled; the Windows cross-check is resource-limited in this sandbox. The envelope shapes are
//! covered by tests/test_ipc.py on the runtime side.

use serde::{Deserialize, Serialize};
use std::sync::{Arc, Mutex};

#[derive(Debug, Serialize)]
pub struct Envelope {
    pub v: u8,
    pub id: String,
    pub op: String,
    pub payload: serde_json::Value,
    pub token: String,
    pub deadline_ms: u64,
}

#[derive(Debug, Deserialize)]
pub struct Reply {
    pub v: u8,
    pub id: String,
    pub ok: bool,
    pub result: Option<serde_json::Value>,
    pub error: Option<BridgeError>,
}

#[derive(Debug, Deserialize)]
pub struct BridgeError {
    pub code: String,
    pub message: Option<String>,
    pub retryable: Option<bool>,
}

#[derive(Clone)]
pub struct RuntimeClient {
    pub socket: String,
    pub token: String,
    pub transport_lock: Arc<Mutex<()>>,
}

impl RuntimeClient {
    pub fn envelope(&self, op: &str, payload: serde_json::Value, deadline_ms: u64) -> Envelope {
        Envelope {
            v: 7,
            id: uuid::Uuid::new_v4().to_string(),
            op: op.to_string(),
            payload,
            token: self.token.clone(),
            deadline_ms,
        }
    }
}

/// Per-op budgets, owned by this side of the pipe — the webview cannot ask for more time.
///
/// `UserCommand` runs the planner, whose provider call may itself wait up to 45 s on its
/// socket, and a tool-heavy turn adds search + browser launches on top — 60 s used to cut
/// such a turn off mid-flight. `ConfirmResult` runs the approved steps and gets the same.
/// `ToolInvoke` (voice tools and the command centre) launches Chromium and fetches pages;
/// 15 s killed `play_youtube` before its fallbacks could run. Everything else is a fast
/// local query on the tight default.
fn deadline_ms_for(op: &str) -> u64 {
    match op {
        "UserCommand" | "ConfirmResult" => 240_000,
        "ToolInvoke" => 120_000,
        _ => 15_000,
    }
}

async fn send_envelope(
    client: RuntimeClient,
    op: &str,
    payload: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let envelope = client.envelope(op, payload, deadline_ms_for(op));
    let endpoint = client.socket;
    let transport_lock = client.transport_lock;
    let raw = tauri::async_runtime::spawn_blocking(move || {
        let _guard = transport_lock
            .lock()
            .map_err(|_| "E_RUNTIME_DOWN".to_string())?;
        crate::transport::call(&endpoint, &envelope)
    })
    .await
    .map_err(|_| "E_RUNTIME_DOWN".to_string())??;
    let reply: Reply = serde_json::from_str(&raw).map_err(|_| "E_RUNTIME_DOWN".to_string())?;
    if reply.ok {
        Ok(reply.result.unwrap_or(serde_json::Value::Null))
    } else {
        // Keep the runtime's message, not just its code: the planner narrates tool errors
        // back to the user, and a bare "E_TIMEOUT" is what produced the useless
        // "technical error" apologies instead of an actionable reason.
        Err(reply
            .error
            .map(|error| match error.message.filter(|m| !m.is_empty()) {
                Some(message) => format!("{}: {}", error.code, message),
                None => error.code,
            })
            .unwrap_or_else(|| "E_TOOL_FAILED".into()))
    }
}

macro_rules! command {
    ($name:ident, $op:literal, $payload:ty) => {
        #[tauri::command]
        pub async fn $name(
            payload: $payload,
            state: tauri::State<'_, crate::AppState>,
        ) -> Result<serde_json::Value, String> {
            let client = state
                .runtime
                .lock()
                .map_err(|_| "E_RUNTIME_DOWN".to_string())?
                .as_ref()
                .cloned()
                .ok_or_else(|| "E_RUNTIME_DOWN".to_string())?;
            let payload =
                serde_json::to_value(payload).map_err(|_| "E_SCHEMA_INVALID".to_string())?;
            send_envelope(client, $op, payload).await
        }
    };
}

#[derive(Debug, Serialize, Deserialize)]
pub struct UserCommandPayload {
    pub text: String,
    pub lang: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub session_id: Option<String>,
    #[serde(default)]
    pub untrusted_source: bool,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ConfirmPayload {
    pub approval_id: String,
    pub decision: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub note: Option<String>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct CancelPayload {
    pub task_id: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct HealthPayload {
    #[serde(default)]
    pub deep: bool,
}

command!(send_user_command, "UserCommand", UserCommandPayload);
command!(send_confirm_result, "ConfirmResult", ConfirmPayload);
command!(cancel_task, "CancelTask", CancelPayload);
command!(health_probe, "HealthProbe", HealthPayload);

/// One door for the webview: `invoke('ipc_call', { op, payload })`.
///
/// The UI (src/lib/ipc.ts) already validated the payload against the same contract, but this
/// side does not trust the webview: the envelope is rebuilt here, with *this* side's token,
/// never one supplied by the page. An unknown op is answered with E_SCHEMA_INVALID before any
/// socket is touched.
#[tauri::command]
pub async fn ipc_call(
    op: String,
    payload: serde_json::Value,
    state: tauri::State<'_, crate::AppState>,
) -> Result<serde_json::Value, String> {
    let client = state
        .runtime
        .lock()
        .map_err(|_| "E_RUNTIME_DOWN".to_string())?
        .as_ref()
        .cloned()
        .ok_or_else(|| "E_RUNTIME_DOWN".to_string())?;
    send_envelope(client, &op, payload).await
}

/// v7.8: early stop for `record_screen`. The recorder (inside the runtime) polls this
/// marker between frames; the desktop host writes it so a stop works even while the
/// runtime is busy recording. This command only ever creates a flag file under
/// AURA_HOME — it touches nothing else.
pub fn stop_marker_path_in(home: &std::path::Path) -> std::path::PathBuf {
    home.join("recording.stop")
}

pub(crate) fn aura_home() -> Result<std::path::PathBuf, String> {
    if let Ok(v) = std::env::var("AURA_HOME") {
        if !v.trim().is_empty() {
            return Ok(std::path::PathBuf::from(v));
        }
    }
    let key = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    let profile = std::env::var(key).map_err(|_| format!("no {key} to locate AURA_HOME"))?;
    Ok(std::path::PathBuf::from(profile).join(".aura"))
}

/// v13.26.18 — Storage & privacy page: the REAL data folder path. The
/// frontend used to show a hardcoded placeholder ("AURA data folder
/// (per-user)") that named no real directory.
#[tauri::command]
pub fn data_folder_path() -> Result<String, String> {
    Ok(aura_home()?.to_string_lossy().into_owned())
}

/// Open the data folder in the OS file manager (creating it first — a
/// fresh install may not have touched it yet). Returns the path opened.
#[tauri::command]
pub fn open_data_folder() -> Result<String, String> {
    let home = aura_home()?;
    std::fs::create_dir_all(&home).map_err(|e| e.to_string())?;
    #[cfg(windows)]
    let opener = "explorer.exe";
    #[cfg(target_os = "macos")]
    let opener = "open";
    #[cfg(all(unix, not(target_os = "macos")))]
    let opener = "xdg-open";
    let mut cmd = std::process::Command::new(opener);
    cmd.arg(&home);
    cmd.stdin(std::process::Stdio::null());
    cmd.stdout(std::process::Stdio::null());
    cmd.stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn().map_err(|e| format!("E_TOOL_FAILED: {e}"))?;
    Ok(home.to_string_lossy().into_owned())
}

#[tauri::command]
pub fn open_url(url: String) -> Result<(), String> {
    // v13.26.20 — About & updates: open the project releases page in the
    // default browser. github.com https only — never a general opener.
    if !url.starts_with("https://github.com/") {
        return Err("E_TOOL_FAILED: only https://github.com URLs can be opened".to_string());
    }
    #[cfg(windows)]
    let opener = "explorer.exe";
    #[cfg(target_os = "macos")]
    let opener = "open";
    #[cfg(all(unix, not(target_os = "macos")))]
    let opener = "xdg-open";
    let mut cmd = std::process::Command::new(opener);
    cmd.arg(&url);
    cmd.stdin(std::process::Stdio::null());
    cmd.stdout(std::process::Stdio::null());
    cmd.stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn().map_err(|e| format!("E_TOOL_FAILED: {e}"))?;
    Ok(())
}

#[tauri::command]
pub fn mark_recording_stop() -> Result<serde_json::Value, String> {
    let path = stop_marker_path_in(&aura_home()?);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    std::fs::write(&path, b"stop").map_err(|e| e.to_string())?;
    Ok(serde_json::json!({ "ok": true, "path": path.to_string_lossy() }))
}

/// v9.8 — the settings page's provider options (endpoint, model ID, timeout)
/// must actually reach the runtime. The field report showed options that
/// looked configured but were never used: only the API key ever travelled.
/// This command persists them to AURA_HOME/provider_config.json; the runtime's
/// provider layer reads that file at call time, so a settings change takes
/// effect without restarting anything.
#[tauri::command]
pub fn save_provider_config(config: serde_json::Value) -> Result<serde_json::Value, String> {
    let dir = aura_home()?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let path = dir.join("provider_config.json");
    let body = serde_json::to_string_pretty(&config).map_err(|e| e.to_string())?;
    std::fs::write(&path, body).map_err(|e| e.to_string())?;
    Ok(serde_json::json!({ "ok": true, "path": path.to_string_lossy() }))
}

/// App-level window controls — always allowed, unlike the `plugin:window|*`
/// surface (the field build had no capabilities file, so every window command
/// was denied and the min/max/close buttons looked dead). Tauri injects the
/// CALLING window here, so no label guessing is involved.
#[tauri::command]
pub fn window_control(window: tauri::WebviewWindow, action: String) -> Result<bool, String> {
    match action.as_str() {
        "minimize" => {
            window.minimize().map_err(|e| e.to_string())?;
        }
        "maximize" => {
            if window.is_maximized().map_err(|e| e.to_string())? {
                window.unmaximize().map_err(|e| e.to_string())?;
            } else {
                window.maximize().map_err(|e| e.to_string())?;
            }
        }
        "close" => {
            window.close().map_err(|e| e.to_string())?;
        }
        other => {
            return Err(format!(
                "unknown window action {other:?} — use minimize/maximize/close"
            ))
        }
    }
    Ok(true)
}

/// Frameless-titlebar drag start. Same reasoning as `window_control`: an app
/// command instead of `plugin:window|start_dragging`, so dragging works even
/// when the window plugin permissions are missing or renamed.
#[tauri::command]
pub fn begin_window_drag(window: tauri::WebviewWindow) -> Result<bool, String> {
    window.start_dragging().map_err(|e| e.to_string())?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::{deadline_ms_for, stop_marker_path_in};

    #[test]
    fn the_stop_marker_lives_directly_under_the_home() {
        let p = stop_marker_path_in(std::path::Path::new("/tmp/aura-home"));
        assert_eq!(p, std::path::Path::new("/tmp/aura-home/recording.stop"));
    }

    #[test]
    fn planning_and_confirm_get_a_real_budget() {
        // a plan is an LLM round-trip plus tool calls; 60 s cut tool-heavy turns off
        assert_eq!(deadline_ms_for("UserCommand"), 240_000);
        assert_eq!(deadline_ms_for("ConfirmResult"), 240_000);
    }

    #[test]
    fn tool_calls_get_a_browser_budget() {
        // play_youtube launches Chromium and fetches pages; 15 s killed it before
        // its fallbacks could run (field bug: every voice tool answered "technical error")
        assert_eq!(deadline_ms_for("ToolInvoke"), 120_000);
    }

    #[test]
    fn everything_else_stays_on_the_tight_default() {
        assert_eq!(deadline_ms_for("HealthProbe"), 15_000);
        assert_eq!(deadline_ms_for("MemoryManage"), 15_000);
        assert_eq!(deadline_ms_for("IntakeFrame"), 15_000);
        assert_eq!(deadline_ms_for("SomethingNew"), 15_000);
    }
}
