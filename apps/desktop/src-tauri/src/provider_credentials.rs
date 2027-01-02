//! Provider credentials shared by the Settings UI, voice bridge, and runtime sidecar.
//!
//! Secrets are written only to the OS credential store. The UI can ask whether a provider is
//! configured, but there is deliberately no command that returns a stored key.
use keyring::Entry;
use zeroize::Zeroizing;

const KEYRING_SERVICE: &str = "ai.arena.aura.desktop";
const GEMINI_KEYRING_USER: &str = "gemini-api-key";
// v13.26.46 audit BUG-07: grok account removed with the xAI adapter
// (v13.25.11) — a stale "grok-api-key" entry may linger in the OS store
// on old installs; nothing maps to it anymore, so it is simply inert.
// v10.0 — the user runs THREE reasoning APIs now (Gemini via the nemotron slot,
// Groq, OpenRouter) plus Tavily research: each gets its own keyring entry.
const GROQ_KEYRING_USER: &str = "groq-api-key";
const OPENROUTER_KEYRING_USER: &str = "openrouter-api-key";
const TAVILY_KEYRING_USER: &str = "tavily-api-key";

fn account_for(provider: &str) -> Result<&'static str, String> {
    match provider {
        "gemini" => Ok(GEMINI_KEYRING_USER),
        "groq" => Ok(GROQ_KEYRING_USER),
        "openrouter" => Ok(OPENROUTER_KEYRING_USER),
        "tavily" => Ok(TAVILY_KEYRING_USER),
        _ => Err("E_SCHEMA_INVALID".to_string()),
    }
}

pub(crate) fn credential_entry(provider: &str) -> Result<Entry, String> {
    Entry::new(KEYRING_SERVICE, account_for(provider)?)
        .map_err(|_| "E_CREDENTIAL_STORE".to_string())
}

pub(crate) fn validate_api_key(api_key: &str) -> Result<(), String> {
    if !(20..=512).contains(&api_key.len())
        || !api_key.is_ascii()
        || api_key.bytes().any(|byte| byte.is_ascii_whitespace())
    {
        return Err("E_SCHEMA_INVALID".to_string());
    }
    Ok(())
}

pub(crate) fn read_api_key(provider: &str) -> Result<Zeroizing<String>, String> {
    credential_entry(provider)?
        .get_password()
        .map(Zeroizing::new)
        .map_err(|error| match error {
            keyring::Error::NoEntry => "E_CONFIG_MISSING".to_string(),
            _ => "E_CREDENTIAL_STORE".to_string(),
        })
}

/// Read a key only for child-process environment setup. The caller gets a zeroizing owner and
/// must never log, serialize, or return it to the webview.
pub(crate) fn stored_api_key(provider: &str) -> Option<Zeroizing<String>> {
    read_api_key(provider)
        .ok()
        .filter(|value| !value.trim().is_empty())
}

/// v13.26.18 — probe for Settings → Storage & privacy (never returns a
/// secret): "windows-credential-manager" when the OS store answers —
/// entry present OR simply NoEntry — else "unavailable". The page shows
/// this verbatim instead of a hardcoded claim.
#[tauri::command]
pub async fn secret_protection_status() -> String {
    // v13.26.22 — get_password is a blocking credential-manager RPC; keep
    // it off the main thread (spawn_blocking, like provider_key_status).
    tauri::async_runtime::spawn_blocking(|| match credential_entry("gemini") {
        Ok(entry) => match entry.get_password() {
            Ok(_) => "windows-credential-manager",
            Err(keyring::Error::NoEntry) => "windows-credential-manager",
            Err(_) => "unavailable",
        },
        Err(_) => "unavailable",
    })
    .await
    .unwrap_or("unavailable")
    .to_string()
}

#[tauri::command]
pub async fn provider_key_status(provider: String) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || match read_api_key(&provider) {
        Ok(key) => Ok(!key.trim().is_empty()),
        Err(code) if code == "E_CONFIG_MISSING" => Ok(false),
        Err(code) => Err(code),
    })
    .await
    .map_err(|_| "E_CREDENTIAL_STORE".to_string())?
}

#[tauri::command]
pub async fn save_provider_api_key(provider: String, api_key: String) -> Result<(), String> {
    let api_key = Zeroizing::new(api_key);
    validate_api_key(api_key.trim())?;
    // Validate the provider before spawning so unsupported names fail as schema errors.
    account_for(&provider)?;
    tauri::async_runtime::spawn_blocking(move || {
        credential_entry(&provider)?
            .set_password(api_key.trim())
            .map_err(|_| "E_CREDENTIAL_STORE".to_string())
    })
    .await
    .map_err(|_| "E_CREDENTIAL_STORE".to_string())?
}

#[tauri::command]
pub async fn remove_provider_api_key(provider: String) -> Result<(), String> {
    account_for(&provider)?;
    tauri::async_runtime::spawn_blocking(move || {
        match credential_entry(&provider)?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(_) => Err("E_CREDENTIAL_STORE".to_string()),
        }
    })
    .await
    .map_err(|_| "E_CREDENTIAL_STORE".to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_supported_provider_ids_map_to_credentials() {
        assert_eq!(account_for("gemini").unwrap(), "gemini-api-key");
        assert_eq!(account_for("grok").unwrap_err(), "E_SCHEMA_INVALID");
        assert_eq!(account_for("groq").unwrap(), "groq-api-key");
        assert_eq!(account_for("openrouter").unwrap(), "openrouter-api-key");
        assert_eq!(account_for("tavily").unwrap(), "tavily-api-key");
        assert_eq!(account_for("other").unwrap_err(), "E_SCHEMA_INVALID");
    }

    #[test]
    fn key_validation_is_bounded_and_rejects_whitespace() {
        assert!(validate_api_key(&"k".repeat(24)).is_ok());
        assert_eq!(validate_api_key("short").unwrap_err(), "E_SCHEMA_INVALID");
        let spaced = format!("{} {}", "k".repeat(20), "k".repeat(20));
        assert_eq!(validate_api_key(&spaced).unwrap_err(), "E_SCHEMA_INVALID");
        assert_eq!(
            validate_api_key(&"k".repeat(513)).unwrap_err(),
            "E_SCHEMA_INVALID"
        );
    }
}
