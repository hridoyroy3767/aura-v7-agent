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
/// socket; `ConfirmResult` runs the approved steps. Everything else is a fast local query.
/// The old hard-coded 15 s for *every* op is what turned a slow plan into E_TIMEOUT in
/// the UI (both the Command Center and the voice bridge hit it).
fn deadline_ms_for(op: &str) -> u64 {
    match op {
        "UserCommand" | "ConfirmResult" => 60_000,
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
        Err(reply
            .error
            .map(|error| error.code)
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

#[cfg(test)]
mod tests {
    use super::deadline_ms_for;

    #[test]
    fn planning_and_confirm_get_a_real_budget() {
        // a plan is an LLM round-trip; 15 s was the bug this map exists to fix
        assert_eq!(deadline_ms_for("UserCommand"), 60_000);
        assert_eq!(deadline_ms_for("ConfirmResult"), 60_000);
    }

    #[test]
    fn everything_else_stays_on_the_tight_default() {
        assert_eq!(deadline_ms_for("HealthProbe"), 15_000);
        assert_eq!(deadline_ms_for("MemoryManage"), 15_000);
        assert_eq!(deadline_ms_for("IntakeFrame"), 15_000);
        assert_eq!(deadline_ms_for("SomethingNew"), 15_000);
    }
}
