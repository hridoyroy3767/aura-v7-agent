//! Sidecar supervision: the runtime is a child process that may die.
//!
//! Contract: 3 restart attempts with backoff, then safe mode (chat unavailable, app usable).
//! Safe mode is not a crash screen: the shell stays up, the status chip says why.

use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::Duration;
use tauri::Manager;
use zeroize::Zeroizing;

const GEMINI_KEYRING_SERVICE: &str = "ai.arena.aura.desktop";
const GEMINI_KEYRING_USER: &str = "gemini-api-key";

fn stored_gemini_key() -> Option<Zeroizing<String>> {
    keyring::Entry::new(GEMINI_KEYRING_SERVICE, GEMINI_KEYRING_USER)
        .ok()?
        .get_password()
        .ok()
        .filter(|value| !value.trim().is_empty())
        .map(Zeroizing::new)
}

pub const MAX_RESTARTS: u32 = 3;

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
        }
    }

    /// Spawn the runtime with the session token in its environment (never on the command line).
    /// Packaged builds set AURA_RUNTIME_BIN to the frozen runtime executable. Debug builds use
    /// `python -m myagent.api.server` from the source tree so relative imports work on Windows too.
    pub fn spawn(&mut self) -> std::io::Result<()> {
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
        // Reuse the user's already consented Gemini credential for text planning.
        // The key is read only from the OS credential store, is never logged or returned to UI,
        // and is zeroized in the host after it has been copied to the sidecar's environment.
        if let Some(api_key) = stored_gemini_key() {
            cmd.env("GEMINI_API_KEY", api_key.trim());
        }
        let log = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(home.join("runtime.log"))?;
        cmd.stdout(Stdio::from(log.try_clone()?))
            .stderr(Stdio::from(log));
        self.child = Some(cmd.spawn()?);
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
                    self.status = Status::SafeMode;
                }
            } else {
                self.status = Status::SafeMode;
            }
        }
        self.status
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
            state.sidecar.lock().unwrap().status = Status::SafeMode;
            *state.runtime.lock().unwrap() = None;
        }
    }
    Ok(())
}

#[tauri::command]
pub fn sidecar_status(state: tauri::State<crate::AppState>) -> Status {
    let mut sup = state.sidecar.lock().unwrap();
    sup.tick()
}
