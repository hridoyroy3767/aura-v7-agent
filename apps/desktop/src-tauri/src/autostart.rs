//! v13.26.17 — Settings → Startup, host side: "Launch at Windows login".
//!
//! The toggle used to save to the frontend store and do nothing. The real
//! mechanism is the per-user Run key
//! (HKCU\Software\Microsoft\Windows\CurrentVersion\Run), written with
//! reg.exe — std-only, no new crates. The value always points at the
//! CURRENT exe, so toggling on after a reinstall/move repairs a stale
//! path. Console windows are suppressed with CREATE_NO_WINDOW, and the
//! command returns the ACTUAL state after the operation so the frontend
//! can report (and revert) honestly when Windows refuses.
use std::path::Path;
use std::process::{Command, Stdio};

const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
const VALUE_NAME: &str = "AURA";

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn run_reg(args: &[&str]) -> Result<std::process::Output, String> {
    let mut cmd = Command::new("reg.exe");
    cmd.args(args);
    cmd.stdin(Stdio::null());
    cmd.stdout(Stdio::piped());
    cmd.stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.output()
        .map_err(|e| format!("E_TOOL_FAILED: reg.exe: {e}"))
}

/// Quote an exe path for the registry value: reg.exe strips one quote
/// level and Windows parses the rest, so spaces in install paths survive.
fn quote_path(path: &Path) -> String {
    format!("\"{}\"", path.display())
}

fn present() -> bool {
    match run_reg(&["query", RUN_KEY, "/v", VALUE_NAME]) {
        Ok(out) => out.status.success(),
        Err(_) => false,
    }
}

/// Turn launch-at-login on/off for real; returns the ACTUAL state after
/// the operation (the frontend reverts its toggle on any mismatch).
#[tauri::command]
pub async fn set_launch_at_login(enabled: bool) -> Result<bool, String> {
    // v13.26.22 — reg.exe waits (add + verify query) must never block the
    // main thread: the sync form froze the window whenever Defender was
    // slow to spawn reg.exe, and it runs at boot when the pref is on.
    // Same spawn_blocking pattern as provider_key_status.
    tauri::async_runtime::spawn_blocking(move || apply(enabled))
        .await
        .map_err(|e| format!("E_TOOL_FAILED: {e}"))?
}

#[cfg(windows)]
fn apply(enabled: bool) -> Result<bool, String> {
    if enabled {
        let exe = std::env::current_exe().map_err(|e| format!("E_TOOL_FAILED: {e}"))?;
        let data = quote_path(&exe);
        let mut args = vec!["add", RUN_KEY, "/v", VALUE_NAME, "/t", "REG_SZ", "/d"];
        args.push(&data);
        args.push("/f");
        let out = run_reg(&args)?;
        if !out.status.success() {
            let err = String::from_utf8_lossy(&out.stderr);
            return Err(format!("E_TOOL_FAILED: reg add failed: {}", err.trim()));
        }
    } else {
        // Deleting an absent value errors in reg.exe — that IS the desired
        // end state, so only the verification below counts.
        let _ = run_reg(&["delete", RUN_KEY, "/v", VALUE_NAME, "/f"]);
    }
    let actual = present();
    if actual != enabled {
        return Err("E_TOOL_FAILED".to_string());
    }
    Ok(actual)
}

#[cfg(not(windows))]
fn apply(_enabled: bool) -> Result<bool, String> {
    Err("E_UNSUPPORTED".to_string())
}

#[cfg(test)]
mod tests {
    use super::quote_path;
    use std::path::Path;

    #[test]
    fn quote_path_wraps_spaces_in_quotes() {
        assert_eq!(
            quote_path(Path::new(r"C:\Program Files\AURA\aura.exe")),
            "\"C:\\Program Files\\AURA\\aura.exe\""
        );
        assert_eq!(quote_path(Path::new(r"D:\aura.exe")), "\"D:\\aura.exe\"");
    }
}
