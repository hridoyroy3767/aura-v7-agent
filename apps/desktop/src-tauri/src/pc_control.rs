//! v13.26.15 — Settings → PC control, host side: the global emergency-stop
//! shortcut and the transparent PC overlay window.
//!
//! Emergency stop: the user picks an accelerator (default Ctrl+Alt+Shift+S);
//! we canonicalize it (strict modifier+key grammar, so the plugin parser can
//! never panic on garbage), register it with the global-shortcut plugin, and
//! on press emit `aura-emergency-stop` for the frontend shim to act on
//! (toast + voice stop). Registration failure is an honest Err — the
//! Settings page shows "Could not register … (in use by another app)".
//!
//! Overlay window: a fullscreen, transparent, click-through, always-on-top
//! window created on demand and positioned on the chosen monitor. It renders
//! the outline / activity pill / click marker layers the user toggled; the
//! shim shows and hides it with the settings.
use std::sync::Mutex;

use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, State, WebviewUrl,
    WebviewWindowBuilder,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

#[derive(Default)]
pub struct EmergencyState {
    shortcut: Mutex<Option<String>>,
}

/// Canonicalize a user accelerator to the plugin's grammar
/// (`Ctrl+Alt+Shift+S`): 2+ modifiers, then one key (letter/digit, F1–F12,
/// or Space). Electron spellings ("CommandOrControl") normalize to Ctrl —
/// this shell is Tauri, whatever the old hint text claimed.
fn canonicalize_shortcut(raw: &str) -> Result<String, String> {
    let parts: Vec<&str> = raw
        .split('+')
        .map(|p| p.trim())
        .filter(|p| !p.is_empty())
        .collect();
    if parts.len() < 3 {
        return Err("E_SCHEMA_INVALID".to_string());
    }
    let (key_raw, mods) = parts.split_last().expect("len checked above");
    let mut out: Vec<String> = Vec::new();
    for m in mods {
        let canon = match m.to_ascii_lowercase().as_str() {
            "ctrl" | "control" | "commandorcontrol" => "Ctrl",
            "alt" => "Alt",
            "shift" => "Shift",
            "meta" | "command" | "cmd" | "super" | "win" => "Meta",
            _ => return Err("E_SCHEMA_INVALID".to_string()),
        };
        if !out.iter().any(|o| o == canon) {
            out.push(canon.to_string());
        }
    }
    if out.len() < 2 {
        return Err("E_SCHEMA_INVALID".to_string());
    }
    out.push(canonical_key(key_raw)?);
    Ok(out.join("+"))
}

fn canonical_key(raw: &str) -> Result<String, String> {
    let lower = raw.to_ascii_lowercase();
    if lower == "space" {
        return Ok("Space".to_string());
    }
    if lower.len() == 1 {
        let c = lower.chars().next().expect("len checked above");
        if c.is_ascii_alphanumeric() {
            return Ok(c.to_ascii_uppercase().to_string());
        }
        return Err("E_SCHEMA_INVALID".to_string());
    }
    if let Some(rest) = lower.strip_prefix('f') {
        if let Ok(n) = rest.parse::<u32>() {
            if (1..=12).contains(&n) {
                return Ok(format!("F{n}"));
            }
        }
    }
    Err("E_SCHEMA_INVALID".to_string())
}

/// Register the emergency-stop accelerator (`None` unregisters). Returns the
/// canonical accelerator actually registered. In-memory only, like PTT.
#[tauri::command]
pub async fn configure_emergency_shortcut(
    app: AppHandle,
    state: State<'_, EmergencyState>,
    shortcut: Option<String>,
) -> Result<Option<String>, String> {
    let canonical = match shortcut.as_deref() {
        Some(value) => Some(canonicalize_shortcut(value)?),
        None => None,
    };
    let mut current = state
        .shortcut
        .lock()
        .map_err(|_| "E_TOOL_FAILED".to_string())?;
    if *current == canonical {
        return Ok(canonical);
    }
    if let Some(value) = canonical.as_deref() {
        app.global_shortcut()
            .on_shortcut(value, |app, _shortcut, event| {
                if event.state == ShortcutState::Pressed {
                    let _ = app.emit("aura-emergency-stop", ());
                }
            })
            .map_err(|_| "E_TOOL_FAILED".to_string())?;
    }
    if let Some(previous) = current.as_deref() {
        if app.global_shortcut().unregister(previous).is_err() {
            if let Some(value) = canonical.as_deref() {
                let _ = app.global_shortcut().unregister(value);
            }
            return Err("E_TOOL_FAILED".to_string());
        }
    }
    *current = canonical.clone();
    Ok(canonical)
}

/// Show (creating if needed) the transparent overlay window on the chosen
/// monitor: index 0 = primary, N = the Nth monitor after the primary.
#[tauri::command]
pub async fn pc_overlay_show(app: AppHandle, monitor_index: Option<u32>) -> Result<(), String> {
    // v13.26.22 — async command, window CREATED on the main thread via
    // run_on_main_thread. As a sync command this ran on the main thread
    // itself, and WebviewWindowBuilder::build() waits for the
    // window-created event on that same thread — a self-deadlock that
    // froze the whole app at boot (overlay defaults on → created at
    // startup): dead window buttons, agent stuck STARTING, "(Not
    // Responding)" overlay. The frontend also creates it lazily now.
    let primary = app.primary_monitor().ok().flatten();
    let mut ordered: Vec<tauri::Monitor> = Vec::new();
    if let Some(p) = &primary {
        ordered.push(p.clone());
    }
    if let Ok(all) = app.available_monitors() {
        for m in all {
            let dup = ordered
                .iter()
                .any(|o| o.position().x == m.position().x && o.position().y == m.position().y);
            if !dup {
                ordered.push(m);
            }
        }
    }
    let idx = monitor_index.unwrap_or(0) as usize;
    let mon = ordered.get(idx).or_else(|| ordered.first());
    let Some(mon) = mon else {
        return Err("E_NO_MONITOR".to_string());
    };
    let pos = *mon.position();
    let size = *mon.size();

    if let Some(win) = app.get_webview_window("pc-overlay") {
        // v13.26.23 — reposition only, NEVER show from here: visibility
        // follows the webview's own pc_overlay_ready ack (below), so a
        // dead or still-loading webview can never put a fullscreen window
        // over the user's desktop.
        let _ = win.set_position(PhysicalPosition { x: pos.x, y: pos.y });
        let _ = win.set_size(PhysicalSize {
            width: size.width,
            height: size.height,
        });
        let _ = win.set_ignore_cursor_events(true);
        return Ok(());
    }
    let (tx, rx) = std::sync::mpsc::channel::<Result<(), String>>();
    let builder_app = app.clone();
    app.run_on_main_thread(move || {
        let built = (|| -> Result<(), String> {
            let win = WebviewWindowBuilder::new(
                &builder_app,
                "pc-overlay",
                WebviewUrl::App("index.html?overlay=pccontrol".into()),
            )
            .title("AURA PC control overlay")
            .transparent(true)
            .decorations(false)
            .always_on_top(true)
            .skip_taskbar(true)
            .resizable(false)
            .shadow(false)
            // v13.26.23 — created HIDDEN; the overlay webview shows itself
            // via pc_overlay_ready once it is actually painting.
            .visible(false)
            .build()
            .map_err(|e| e.to_string())?;
            let _ = win.set_position(PhysicalPosition { x: pos.x, y: pos.y });
            let _ = win.set_size(PhysicalSize {
                width: size.width,
                height: size.height,
            });
            let _ = win.set_ignore_cursor_events(true);
            Ok(())
        })();
        let _ = tx.send(built);
    })
    .map_err(|e| e.to_string())?;
    rx.recv().map_err(|_| "E_TOOL_FAILED".to_string())?
}

/// Show the overlay window — callable only from the overlay webview
/// itself (its mount / a config receipt), so visibility always follows a
/// live, listening webview. A crashed or hung webview leaves the window
/// hidden forever: the safe failure mode for a fullscreen surface.
#[tauri::command]
pub async fn pc_overlay_ready(app: AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("pc-overlay") {
        win.show().map_err(|_| "E_TOOL_FAILED".to_string())?;
    }
    Ok(())
}

/// Hide the overlay window (it stays created for a cheap re-show).
#[tauri::command]
pub async fn pc_overlay_hide(app: AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("pc-overlay") {
        win.hide().map_err(|_| "E_TOOL_FAILED".to_string())?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::canonicalize_shortcut;

    #[test]
    fn canonicalizes_common_spellings() {
        assert_eq!(
            canonicalize_shortcut("Ctrl+Alt+Shift+S").as_deref(),
            Ok("Ctrl+Alt+Shift+S")
        );
        assert_eq!(
            canonicalize_shortcut("CommandOrControl+Alt+Shift+S").as_deref(),
            Ok("Ctrl+Alt+Shift+S")
        );
        assert_eq!(
            canonicalize_shortcut("ctrl+shift+f9").as_deref(),
            Ok("Ctrl+Shift+F9")
        );
        assert_eq!(
            canonicalize_shortcut("Alt+Shift+Space").as_deref(),
            Ok("Alt+Shift+Space")
        );
    }

    #[test]
    fn refuses_unsafe_or_ambiguous_accelerators() {
        assert!(canonicalize_shortcut("S").is_err()); // no modifiers
        assert!(canonicalize_shortcut("Ctrl+S").is_err()); // only one modifier
        assert!(canonicalize_shortcut("Ctrl+Alt+;").is_err()); // punctuation key
        assert!(canonicalize_shortcut("Ctrl+Alt+banana").is_err()); // unknown key
        assert!(canonicalize_shortcut("Ctrl+Alt+F13").is_err()); // no such F-key
        assert!(canonicalize_shortcut("").is_err());
    }
}
