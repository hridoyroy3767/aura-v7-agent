//! Opt-in global push-to-talk shortcut and its native companion overlay state.
//!
//! The shortcut only controls microphone transmission in an already-started Live session.
//! It never starts microphone capture. Voice transcript commands still require an explicit
//! user action and pass through UserCommand.
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Mutex,
};

use tauri::{AppHandle, Emitter, Manager, State};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

const ALLOWED_SHORTCUTS: &[&str] = &["Alt+Shift+Space", "Ctrl+Alt+Space", "Alt+Shift+F9"];

#[derive(Default)]
pub struct PttState {
    shortcut: Mutex<Option<String>>,
    pressed: AtomicBool,
    companion_enabled: AtomicBool,
}

impl PttState {
    fn transition(&self, pressed: bool) -> bool {
        self.pressed.swap(pressed, Ordering::AcqRel) != pressed
    }
}

fn validate_shortcut(shortcut: &str) -> Result<(), String> {
    if ALLOWED_SHORTCUTS.contains(&shortcut) {
        Ok(())
    } else {
        Err("E_SCHEMA_INVALID".to_string())
    }
}

/// Configure one reviewed global shortcut, or unregister it with `None`.
/// This setting is intentionally in-memory and resets when AURA exits.
#[tauri::command]
pub fn configure_ptt_shortcut(
    app: AppHandle,
    state: State<'_, PttState>,
    shortcut: Option<String>,
) -> Result<(), String> {
    if let Some(value) = shortcut.as_deref() {
        validate_shortcut(value)?;
    }

    let mut current = state
        .shortcut
        .lock()
        .map_err(|_| "E_TOOL_FAILED".to_string())?;
    if *current == shortcut {
        return Ok(());
    }

    if let Some(value) = shortcut.as_deref() {
        app.global_shortcut()
            .on_shortcut(value, |app, _shortcut, event| {
                handle_shortcut_event(app, event.state);
            })
            .map_err(|_| "E_TOOL_FAILED".to_string())?;
    }

    if let Some(previous) = current.as_deref() {
        if app.global_shortcut().unregister(previous).is_err() {
            if let Some(value) = shortcut.as_deref() {
                let _ = app.global_shortcut().unregister(value);
            }
            return Err("E_TOOL_FAILED".to_string());
        }
    }

    let enabled = shortcut.is_some();
    *current = shortcut;
    drop(current);
    if state.transition(false) {
        publish_ptt_state(&app, false);
    }
    let _ = app.emit("aura-ptt-config", enabled);
    Ok(())
}

#[tauri::command]
pub fn ptt_shortcut_status(state: State<'_, PttState>) -> Result<Option<String>, String> {
    state
        .shortcut
        .lock()
        .map(|shortcut| shortcut.clone())
        .map_err(|_| "E_TOOL_FAILED".to_string())
}

/// Show or hide the persistent floating character. It is opt-in and only lasts for this run.
#[tauri::command]
pub fn set_companion_overlay(
    app: AppHandle,
    state: State<'_, PttState>,
    enabled: bool,
) -> Result<(), String> {
    state.companion_enabled.store(enabled, Ordering::Release);
    if enabled || state.pressed.load(Ordering::Acquire) {
        if let Some(overlay) = app.get_webview_window("companion-overlay") {
            overlay.show().map_err(|_| "E_TOOL_FAILED".to_string())?;
        } else {
            state.companion_enabled.store(false, Ordering::Release);
            return Err("E_TOOL_FAILED".to_string());
        }
    } else if let Some(overlay) = app.get_webview_window("companion-overlay") {
        overlay.hide().map_err(|_| "E_TOOL_FAILED".to_string())?;
    }
    let _ = app.emit("aura-companion-config", enabled);
    Ok(())
}

#[tauri::command]
pub fn companion_overlay_status(state: State<'_, PttState>) -> bool {
    state.companion_enabled.load(Ordering::Acquire)
}

pub(crate) fn handle_shortcut_event(app: &AppHandle, event_state: ShortcutState) {
    let pressed = event_state == ShortcutState::Pressed;
    let Some(state) = app.try_state::<PttState>() else {
        return;
    };
    if !state.transition(pressed) {
        return;
    }
    publish_ptt_state(app, pressed);
}

fn publish_ptt_state(app: &AppHandle, pressed: bool) {
    if let Some(state) = app.try_state::<PttState>() {
        if let Some(overlay) = app.get_webview_window("companion-overlay") {
            if state.companion_enabled.load(Ordering::Acquire) || pressed {
                let _ = overlay.show();
            } else {
                let _ = overlay.hide();
            }
        }
    }
    let _ = app.emit("aura-ptt", pressed);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shortcut_allowlist_is_closed_and_reviewed() {
        for value in ALLOWED_SHORTCUTS {
            assert!(validate_shortcut(value).is_ok());
        }
        assert_eq!(
            validate_shortcut("Alt+Space").unwrap_err(),
            "E_SCHEMA_INVALID"
        );
        assert_eq!(validate_shortcut("Ctrl+C").unwrap_err(), "E_SCHEMA_INVALID");
    }

    #[test]
    fn pressed_state_only_publishes_transitions() {
        let state = PttState::default();
        assert!(state.transition(true));
        assert!(!state.transition(true));
        assert!(state.transition(false));
        assert!(!state.transition(false));
    }
}
