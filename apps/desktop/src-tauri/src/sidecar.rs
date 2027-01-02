//! Sidecar supervision: the runtime is a child process that may die.
//!
//! Contract: 3 restart attempts with backoff, then safe mode (chat unavailable, app usable).
//! Safe mode is not a crash screen: the shell stays up, the status chip says why — and v7.3
//! it self-heals: a slow background retry every 30 s (a frozen runtime can be blocked by an
//! antivirus scan for minutes), and the shell's ↻ forces an immediate restart through
//! `sidecar_restart`. Safe mode is sticky *visibly* (the chip keeps saying it) but never
//! permanently fatal without one of those two paths.

use crate::provider_credentials;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};
use tauri::Manager;

#[cfg(windows)]
mod job;

/// v9.8 — clear leftovers before a spawn. The field log showed TWO runtimes
/// starting back-to-back and fighting over the pipe name (the loser stormed
/// 97k named-pipe errors). A spawn must own the name alone.
///
/// v13.26.46 audit BUG-04: the old `taskkill /F /IM aura-runtime.exe` killed
/// by IMAGE NAME — any aura-runtime.exe on the machine, including another
/// user's session or a second install. Now scoped: we hold the
/// single-instance mutex before any Supervisor exists (lib.rs), so a
/// `runtime.pid` in OUR runtime home can only name an orphaned child of a
/// dead AURA. Kill exactly that PID, and only while it is still our binary
/// (image-name re-checked via tasklist, so a recycled PID is never shot).
fn kill_stale_runtimes() {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let pid_path = runtime_home().join("runtime.pid");
        let Ok(text) = std::fs::read_to_string(&pid_path) else {
            return;
        };
        let Ok(pid) = text.trim().parse::<u32>() else {
            return;
        };
        if pid == 0 {
            return;
        }
        let listed = std::process::Command::new("tasklist")
            .args(["/FI", &format!("PID eq {pid}"), "/FO", "CSV", "/NH"])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .output();
        let ours = listed
            .map(|o| {
                String::from_utf8_lossy(&o.stdout)
                    .to_ascii_lowercase()
                    .contains("aura-runtime.exe")
            })
            .unwrap_or(false);
        if ours {
            let _ = std::process::Command::new("taskkill")
                .args(["/F", "/PID", &pid.to_string()])
                .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
    }
}

pub const MAX_RESTARTS: u32 = 3;
/// In safe mode the supervisor still tries again this often — an antivirus scan or a
/// slow disk can outlive the rapid-restart budget, and a permanent dead end helps nobody.
pub const SAFE_MODE_RETRY: Duration = Duration::from_secs(30);

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
pub enum Status {
    Starting,
    Running,
    Restarting(u32),
    SafeMode,
}

pub struct Supervisor {
    pub status: Status,
    child: Option<Child>,
    token: String,
    restarts: u32,
    /// When safe mode was last entered or retried — drives the slow self-heal.
    last_safe_attempt: Instant,
    /// Test-only launch hook: lets the restart state machine be exercised
    /// without spawning the real Python runtime.
    #[cfg(test)]
    spawn_override: Option<Box<dyn FnMut() -> std::io::Result<Child> + Send>>,
    /// Windows-only kill-on-close Job Object: a crashed host cannot leave the
    /// runtime child behind (see `job.rs` for the honest scope).
    #[cfg(windows)]
    job: Option<job::Job>,
}

pub fn runtime_home() -> PathBuf {
    if let Some(path) = std::env::var_os("AURA_HOME") {
        return PathBuf::from(path);
    }
    #[cfg(windows)]
    let base = std::env::var_os("USERPROFILE");
    #[cfg(not(windows))]
    let base = std::env::var_os("HOME");
    PathBuf::from(base.unwrap_or_else(|| ".".into())).join(".aura")
}

pub fn new_session_token() -> String {
    uuid::Uuid::new_v4().simple().to_string() + &uuid::Uuid::new_v4().simple().to_string()
}

impl Supervisor {
    pub fn new(token: String) -> Self {
        Self {
            status: Status::Starting,
            child: None,
            token,
            restarts: 0,
            last_safe_attempt: Instant::now(),
            #[cfg(test)]
            spawn_override: None,
            #[cfg(windows)]
            job: None,
        }
    }

    /// Safe mode, visibly: the chip says it and the slow self-heal clock starts now.
    pub fn enter_safe_mode(&mut self) {
        self.status = Status::SafeMode;
        self.last_safe_attempt = Instant::now();
    }

    /// Spawn the runtime with the session token in its environment (never on the command line).
    /// Packaged builds set AURA_RUNTIME_BIN to the frozen runtime executable. Debug builds use
    /// `python -m myagent.api.server` from the source tree so relative imports work on Windows too.
    pub fn spawn(&mut self) -> std::io::Result<()> {
        #[cfg(test)]
        {
            if let Some(launch) = self.spawn_override.as_mut() {
                self.child = Some(launch()?);
                self.status = Status::Running;
                return Ok(());
            }
        }
        // v9.8 — one runtime owns the pipe name. Kill leftovers (zombies from a
        // failed kill or a double spawn) BEFORE starting a fresh one.
        kill_stale_runtimes();
        let home = runtime_home();
        std::fs::create_dir_all(&home)?;
        let mut cmd;
        let cwd;
        if let Some(executable) = std::env::var_os("AURA_RUNTIME_BIN") {
            cmd = Command::new(executable);
            cwd = home.clone();
        } else if cfg!(debug_assertions) {
            let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .ancestors()
                .nth(3)
                .ok_or_else(|| std::io::Error::other("could not locate AURA workspace root"))?
                .to_path_buf();
            let python = std::env::var_os("AURA_PYTHON_BIN").unwrap_or_else(|| {
                if cfg!(windows) {
                    "python".into()
                } else {
                    "python3".into()
                }
            });
            cmd = Command::new(python);
            cmd.args(["-m", "myagent.api.server"]);
            cmd.env("PYTHONPATH", root.join("runtime"));
            cwd = root;
        } else {
            return Err(std::io::Error::new(
                std::io::ErrorKind::NotFound,
                "packaged runtime missing: set AURA_RUNTIME_BIN",
            ));
        }
        cmd.env("AURA_HOME", &home)
            .env("AURA_SESSION_TOKEN", &self.token)
            .current_dir(cwd);
        // Reuse credentials only from the OS credential store. They are never logged or
        // returned to the webview, and each host-side copy is zeroized after child spawn.
        if let Some(api_key) = provider_credentials::stored_api_key("gemini") {
            cmd.env("GEMINI_API_KEY", api_key.trim());
        }
        // v13.26.46 audit BUG-07: the xAI/Grok adapter was removed in
        // v13.25.11 — no consumer reads XAI_API_KEY anymore, so the legacy
        // credential stops being injected (and its keyring account dropped).
        // v10.0 — Groq + OpenRouter join the reasoning chain. Their keys ride
        // the same keyring → env path, so a key saved in Settings works after
        // the sidecar restart that save already triggers.
        if let Some(api_key) = provider_credentials::stored_api_key("groq") {
            cmd.env("GROQ_API_KEY", api_key.trim());
        }
        if let Some(api_key) = provider_credentials::stored_api_key("openrouter") {
            cmd.env("OPENROUTER_API_KEY", api_key.trim());
        }
        // v13.4 field fix (runtime.log 2026-12-24): the field log had grown to
        // 8 MB / 121k lines spanning many app versions because nothing ever
        // rotated it. Keep exactly one previous generation (runtime.log.1)
        // and start a fresh file past 5 MB — a support log should be a
        // timeline of NOW, not an archaeology project.
        let log_path = home.join("runtime.log");
        if let Ok(meta) = std::fs::metadata(&log_path) {
            if meta.len() > 5u64 * 1024 * 1024 {
                let _ = std::fs::rename(&log_path, home.join("runtime.log.1"));
            }
        }
        let log = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)?;
        cmd.stdout(Stdio::from(log.try_clone()?))
            .stderr(Stdio::from(log));
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            // v9.4 — the black "terminal" the user saw was this child's
            // auto-allocated console (its output already goes to runtime.log,
            // so the window carried zero information — and because the
            // supervisor revives the runtime, closing it felt impossible).
            // CREATE_NO_WINDOW keeps the process headless but fully
            // supervised.
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        self.child = Some(cmd.spawn()?);
        // v13.26.46 (audit BUG-04): record the child's PID so the NEXT
        // launch's stale-cleanup can kill exactly this process — and never
        // a stranger's aura-runtime.exe selected by image name.
        if let Some(child) = self.child.as_ref() {
            let _ = std::fs::write(home.join("runtime.pid"), child.id().to_string());
        }
        #[cfg(windows)]
        {
            if let Some(child) = self.child.as_mut() {
                // Best effort: an unassignable child runs unbound, never fails launch.
                self.job = job::Job::attach(child);
            }
        }
        self.status = Status::Running;
        Ok(())
    }

    /// Called on a timer. Returns the status the UI should show.
    pub fn tick(&mut self) -> Status {
        let died = match self.child.as_mut() {
            Some(child) => match child.try_wait() {
                Ok(None) => false,
                Ok(Some(_)) => true,
                Err(_) => {
                    let _ = child.kill();
                    let _ = child.wait();
                    true
                }
            },
            None => true,
        };
        if died {
            self.child = None;
            if self.restarts < MAX_RESTARTS {
                self.restarts += 1;
                self.status = Status::Restarting(self.restarts);
                let backoff = Duration::from_millis(250 * 2u64.pow(self.restarts));
                std::thread::sleep(backoff);
                if self.spawn().is_err() && self.restarts == MAX_RESTARTS {
                    self.enter_safe_mode();
                }
            } else {
                self.enter_safe_mode();
            }
        }
        // v7.3 self-heal: safe mode is a waiting room, not a graveyard. Once SAFE_MODE_RETRY
        // has passed with no child, try again — the blockage (AV scan, slow disk) may be gone.
        if self.status == Status::SafeMode
            && self.child.is_none()
            && self.last_safe_attempt.elapsed() >= SAFE_MODE_RETRY
        {
            self.last_safe_attempt = Instant::now();
            self.restarts = 0;
            if self.spawn().is_err() {
                self.enter_safe_mode();
            }
        }
        self.status
    }

    /// Manual restart (the shell's ↻): start fresh — new budget, one spawn attempt.
    /// Ok(()) with `status == Running` means there is a live child again.
    pub fn restart(&mut self) -> std::io::Result<()> {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        kill_stale_runtimes();
        self.restarts = 0;
        self.last_safe_attempt = Instant::now();
        self.spawn()
    }

    pub fn token(&self) -> &str {
        &self.token
    }
}

impl Drop for Supervisor {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            if child.try_wait().ok().flatten().is_none() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

pub fn spawn_and_supervise(app: tauri::AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    if !cfg!(debug_assertions) && std::env::var_os("AURA_RUNTIME_BIN").is_none() {
        let resource_candidate = app
            .path()
            .resource_dir()?
            .join("runtime")
            .join("aura-runtime.exe");
        let exe_dir = std::env::current_exe()?
            .parent()
            .ok_or("could not determine AURA executable directory")?
            .to_path_buf();
        let install_candidate = exe_dir.join("runtime").join("aura-runtime.exe");
        let runtime = if resource_candidate.is_file() {
            resource_candidate
        } else if install_candidate.is_file() {
            install_candidate
        } else {
            return Err(format!(
                "packaged runtime missing; checked {} and {}",
                resource_candidate.display(),
                install_candidate.display()
            )
            .into());
        };
        std::env::set_var("AURA_RUNTIME_BIN", runtime);
    }
    let state: tauri::State<crate::AppState> = app.state();
    let token = state.token.clone();
    let spawn_result = state.sidecar.lock().unwrap().spawn();
    match spawn_result {
        Ok(()) => {
            *state.runtime.lock().unwrap() = Some(crate::bridge::RuntimeClient {
                socket: crate::transport::runtime_endpoint(),
                token,
                transport_lock: std::sync::Arc::new(std::sync::Mutex::new(())),
            });
        }
        Err(error) => {
            eprintln!("runtime not started: {error} — entering safe mode");
            state.sidecar.lock().unwrap().enter_safe_mode();
            *state.runtime.lock().unwrap() = None;
        }
    }
    Ok(())
}

/// The shell's ↻ calls this before re-probing: a forced restart with a fresh budget.
#[tauri::command]
pub fn sidecar_restart(app: tauri::AppHandle) -> Status {
    let state: tauri::State<crate::AppState> = app.state();
    let token = state.token.clone();
    let outcome = state.sidecar.lock().unwrap().restart();
    match outcome {
        Ok(()) => {
            *state.runtime.lock().unwrap() = Some(crate::bridge::RuntimeClient {
                socket: crate::transport::runtime_endpoint(),
                token,
                transport_lock: std::sync::Arc::new(std::sync::Mutex::new(())),
            });
        }
        Err(error) => {
            eprintln!("forced restart failed: {error} — staying in safe mode");
            state.sidecar.lock().unwrap().enter_safe_mode();
            *state.runtime.lock().unwrap() = None;
        }
    }
    // Copy the plain enum out before the State guard drops (E0597 on a tail expression).
    let status = state.sidecar.lock().unwrap().status;
    status
}

#[tauri::command]
pub fn sidecar_status(state: tauri::State<crate::AppState>) -> Status {
    let mut sup = state.sidecar.lock().unwrap();
    sup.tick()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    /// A live-but-idle child: mirrors how `spawn()` picks a Python interpreter.
    fn sleeper() -> Child {
        let python = if cfg!(windows) { "python" } else { "python3" };
        Command::new(python)
            .args(["-c", "import time; time.sleep(300)"])
            .spawn()
            .expect("test sleeper process")
    }

    fn supervisor_with<F>(launch: F) -> Supervisor
    where
        F: FnMut() -> std::io::Result<Child> + Send + 'static,
    {
        let mut sup = Supervisor::new(new_session_token());
        sup.spawn_override = Some(Box::new(launch));
        sup
    }

    /// Kill the current child and leave no child behind, so the next `tick()`
    /// observes exactly one death — the way a crashed runtime looks.
    fn kill_child(sup: &mut Supervisor) {
        if let Some(mut child) = sup.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }

    #[test]
    fn a_live_child_is_not_restarted() {
        let mut sup = supervisor_with(|| Ok(sleeper()));
        sup.spawn().expect("initial spawn");
        assert_eq!(sup.status, Status::Running);
        for _ in 0..5 {
            assert_eq!(sup.tick(), Status::Running);
        }
        assert_eq!(sup.restarts, 0, "a healthy child must never be restarted");
        assert!(sup.child.is_some());
    }

    #[test]
    fn a_killed_child_is_restarted_until_the_cap_then_safe_mode() {
        let mut sup = supervisor_with(|| Ok(sleeper()));
        sup.spawn().expect("initial spawn");
        for expected in 1..=MAX_RESTARTS {
            kill_child(&mut sup);
            let status = sup.tick();
            assert_eq!(
                sup.restarts, expected,
                "restart #{expected} must be counted"
            );
            assert_eq!(
                status,
                Status::Running,
                "respawn must succeed before the cap"
            );
            assert!(
                sup.child.is_some(),
                "respawn must leave a live child behind"
            );
        }
        kill_child(&mut sup);
        assert_eq!(
            sup.tick(),
            Status::SafeMode,
            "the {MAX_RESTARTS}-th death caps it"
        );
        assert_eq!(sup.restarts, MAX_RESTARTS);
        assert_eq!(sup.tick(), Status::SafeMode, "safe mode is sticky");
    }

    #[test]
    fn failed_respawns_report_restarting_and_then_safe_mode() {
        let mut calls = 0u32;
        let mut sup = supervisor_with(move || {
            calls += 1;
            if calls == 1 {
                Ok(sleeper())
            } else {
                Err(std::io::Error::other("simulated spawn failure"))
            }
        });
        sup.spawn().expect("first spawn succeeds");
        kill_child(&mut sup);
        // 1st failed respawn: below the cap → visible Restarting state, not silent.
        assert_eq!(sup.tick(), Status::Restarting(1));
        // The child is still down → the next tick dies again, fails again.
        assert_eq!(sup.tick(), Status::Restarting(2));
        // The 3rd failed attempt hits MAX_RESTARTS → safe mode instead of a loop.
        assert_eq!(sup.tick(), Status::SafeMode);
        assert_eq!(sup.restarts, MAX_RESTARTS);
        assert_eq!(sup.tick(), Status::SafeMode, "safe mode is sticky");
    }

    #[test]
    fn a_failed_respawn_waits_out_its_backoff_before_retrying() {
        let mut calls = 0u32;
        let mut sup = supervisor_with(move || {
            calls += 1;
            if calls == 1 {
                Ok(sleeper())
            } else {
                Err(std::io::Error::other("simulated spawn failure"))
            }
        });
        sup.spawn().expect("first spawn succeeds");
        kill_child(&mut sup);
        let started = Instant::now();
        let status = sup.tick(); // Restarting(1): the first backoff (250ms * 2) runs here
        let waited = started.elapsed();
        assert_eq!(status, Status::Restarting(1));
        assert!(
            waited >= Duration::from_millis(400),
            "must wait out the backoff before retrying, waited {waited:?}"
        );
        assert!(
            waited < Duration::from_secs(10),
            "backoff must stay bounded, waited {waited:?}"
        );
    }
}
