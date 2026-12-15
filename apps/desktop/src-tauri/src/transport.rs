//! Line-protocol transport to the runtime.
//!
//! Windows: named pipe `\\.\pipe\aura-runtime` (the sidecar listens on the same name).
//! Dev/CI:   Unix socket at `$AURA_HOME/runtime.sock` — same envelope, same token.
//!
//! Kept in its own module so the bridge never grows `cfg(windows)` branches.

use std::io::{BufRead, BufReader, Write};
use std::time::{Duration, Instant};

pub fn runtime_endpoint() -> String {
    #[cfg(windows)]
    {
        "aura-runtime".to_string()
    }
    #[cfg(unix)]
    {
        crate::sidecar::runtime_home()
            .join("runtime.sock")
            .to_string_lossy()
            .into_owned()
    }
}

pub fn call(endpoint: &str, envelope: &impl serde::Serialize) -> Result<String, String> {
    let line = serde_json::to_string(envelope).map_err(|_| "E_SCHEMA_INVALID".to_string())?;
    let ready_deadline = Instant::now() + Duration::from_secs(2);
    loop {
        match imp::roundtrip(endpoint, &line) {
            Ok(reply) => return Ok(reply),
            Err(error)
                if error.starts_with("E_RUNTIME_DOWN") && Instant::now() < ready_deadline =>
            {
                std::thread::sleep(Duration::from_millis(50));
            }
            Err(error) => return Err(error),
        }
    }
}

#[cfg(windows)]
mod imp {
    use std::fs::OpenOptions;
    use std::io::{BufRead, BufReader, Write};

    pub fn roundtrip(endpoint: &str, line: &str) -> Result<String, String> {
        let path = format!(r"\\.\pipe\{}", endpoint);
        let mut f = OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        f.write_all(format!("{line}\n").as_bytes())
            .map_err(|e| e.to_string())?;
        f.flush().map_err(|e| e.to_string())?;
        let mut reader = BufReader::new(f);
        let mut out = String::new();
        reader.read_line(&mut out).map_err(|e| e.to_string())?;
        Ok(out)
    }
}

#[cfg(unix)]
mod imp {
    use std::io::{BufRead, BufReader, Write};
    use std::os::unix::net::UnixStream;

    pub fn roundtrip(endpoint: &str, line: &str) -> Result<String, String> {
        let mut s = UnixStream::connect(endpoint).map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        s.write_all(format!("{line}\n").as_bytes())
            .map_err(|e| e.to_string())?;
        let mut reader = BufReader::new(s);
        let mut out = String::new();
        reader.read_line(&mut out).map_err(|e| e.to_string())?;
        Ok(out)
    }
}
