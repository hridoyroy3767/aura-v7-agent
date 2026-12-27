//! Small, non-secret user preferences shared with the Python runtime via AURA_HOME.
use std::{
    fs,
    path::{Path, PathBuf},
};

pub const DEFAULT_LOCATION: &str = "Khulna, Bangladesh";

fn preferences_path(home: &Path) -> PathBuf {
    home.join("preferences.json")
}

fn validate_location(location: &str) -> Result<String, String> {
    let value = location.trim();
    let chars = value.chars().count();
    if !(2..=80).contains(&chars) || value.chars().any(char::is_control) {
        return Err("Location must be 2–80 characters and contain no control characters.".into());
    }
    Ok(value.to_string())
}

pub fn read_default_location_in(home: &Path) -> Result<String, String> {
    let path = preferences_path(home);
    let raw = match fs::read_to_string(&path) {
        Ok(raw) => raw,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
            return Ok(DEFAULT_LOCATION.into())
        }
        Err(err) => return Err(format!("Could not read AURA preferences: {err}")),
    };
    let value: serde_json::Value = serde_json::from_str(&raw).map_err(|_| {
        "AURA preferences file is invalid JSON; fix or remove preferences.json.".to_string()
    })?;
    match value
        .get("default_location")
        .and_then(serde_json::Value::as_str)
    {
        Some(location) if !location.trim().is_empty() => validate_location(location),
        _ => Ok(DEFAULT_LOCATION.into()),
    }
}

pub fn write_default_location_in(home: &Path, location: &str) -> Result<String, String> {
    let location = validate_location(location)?;
    fs::create_dir_all(home).map_err(|err| format!("Could not create AURA data folder: {err}"))?;
    let path = preferences_path(home);
    let mut value = if path.exists() {
        let raw = fs::read_to_string(&path)
            .map_err(|err| format!("Could not read AURA preferences: {err}"))?;
        serde_json::from_str::<serde_json::Value>(&raw).map_err(|_| {
            "AURA preferences file is invalid JSON; refusing to overwrite it.".to_string()
        })?
    } else {
        serde_json::json!({})
    };
    let object = value
        .as_object_mut()
        .ok_or_else(|| "AURA preferences must be a JSON object.".to_string())?;
    object.insert(
        "default_location".into(),
        serde_json::Value::String(location.clone()),
    );
    let encoded = serde_json::to_vec_pretty(&value)
        .map_err(|_| "Could not encode AURA preferences.".to_string())?;
    fs::write(&path, encoded).map_err(|err| format!("Could not save AURA preferences: {err}"))?;
    Ok(location)
}

#[tauri::command]
pub fn get_default_location() -> Result<String, String> {
    read_default_location_in(&crate::sidecar::runtime_home())
}

#[tauri::command]
pub fn set_default_location(location: String) -> Result<String, String> {
    write_default_location_in(&crate::sidecar::runtime_home(), &location)
}

#[cfg(test)]
mod tests {
    use super::{read_default_location_in, write_default_location_in, DEFAULT_LOCATION};
    use std::path::Path;

    #[test]
    fn missing_preferences_use_the_documented_default() {
        let home = std::env::temp_dir().join(format!("aura-pref-default-{}", uuid::Uuid::new_v4()));
        assert_eq!(read_default_location_in(&home).unwrap(), DEFAULT_LOCATION);
    }

    #[test]
    fn location_round_trips_and_preserves_other_preferences() {
        let home = std::env::temp_dir().join(format!("aura-pref-save-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(home.join("preferences.json"), r#"{"theme":"dark"}"#).unwrap();
        assert_eq!(
            write_default_location_in(&home, "  Khulna, Bangladesh  ").unwrap(),
            DEFAULT_LOCATION
        );
        assert_eq!(read_default_location_in(&home).unwrap(), DEFAULT_LOCATION);
        let saved: serde_json::Value =
            serde_json::from_slice(&std::fs::read(home.join("preferences.json")).unwrap()).unwrap();
        assert_eq!(saved["theme"], "dark");
    }

    #[test]
    fn invalid_locations_and_invalid_existing_json_fail_closed() {
        let home = std::env::temp_dir().join(format!("aura-pref-invalid-{}", uuid::Uuid::new_v4()));
        assert!(write_default_location_in(&home, "\nBad\nPlace").is_err());
        assert!(write_default_location_in(&home, &"x".repeat(81)).is_err());
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(home.join("preferences.json"), "not-json").unwrap();
        assert!(write_default_location_in(&home, "Khulna").is_err());
        assert!(read_default_location_in(Path::new(&home)).is_err());
    }
}
