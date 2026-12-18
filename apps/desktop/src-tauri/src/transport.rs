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

/// One call, with a ready window: a cold sidecar (PyInstaller onefile extracts on
/// first run) and a pipe instance being recreated between requests both show up as
/// transient failures — open *and* write/read — so every transport error is shaped
/// as `E_RUNTIME_DOWN: …` and retried inside the window. After the window it is
/// still the same shaped code, which the UI turns into a friendly Bengali hint
/// instead of a raw Win32 string.
pub fn call(endpoint: &str, envelope: &impl serde::Serialize) -> Result<String, String> {
    let line = serde_json::to_string(envelope).map_err(|_| "E_SCHEMA_INVALID".to_string())?;
    let ready_deadline = Instant::now() + Duration::from_secs(4);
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
        // write/read failures (233 "no process on the other end", 109 broken pipe)
        // are transport failures too: same shaped code, same retry, never a raw
        // Win32 string leaking into the UI as if it were an error code.
        f.write_all(format!("{line}\n").as_bytes())
            .map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        f.flush().map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        let mut reader = BufReader::new(f);
        let mut out = String::new();
        reader
            .read_line(&mut out)
            .map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        Ok(out)
    }
}

#[cfg(test)]
mod transport_error_tests {
    use super::*;

    #[test]
    fn a_missing_endpoint_is_a_shaped_runtime_down_not_a_raw_os_error() {
        // open/connect AND write/read must all come back as E_RUNTIME_DOWN: … so the
        // UI shows a friendly hint instead of a raw Win32/io string as the "code".
        let err = imp::roundtrip("aura-missing", "{}").unwrap_err();
        assert!(err.starts_with("E_RUNTIME_DOWN"), "got: {err}");
    }
}

#[cfg(unix)]
mod imp {
    use std::io::{BufRead, BufReader, Write};
    use std::os::unix::net::UnixStream;

    pub fn roundtrip(endpoint: &str, line: &str) -> Result<String, String> {
        let mut s = UnixStream::connect(endpoint).map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        // same rule as Windows: a dropped connection is E_RUNTIME_DOWN, not a raw io string
        s.write_all(format!("{line}\n").as_bytes())
            .map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        let mut reader = BufReader::new(s);
        let mut out = String::new();
        reader
            .read_line(&mut out)
            .map_err(|e| format!("E_RUNTIME_DOWN: {e}"))?;
        Ok(out)
    }
}
