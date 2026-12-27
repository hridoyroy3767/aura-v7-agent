//! v10.0 — REAL provider connection tests, ported from the reference app.
//!
//! Field report (2026-12-23, four screenshots): the reference app's Settings → Providers ran
//! a genuine test per provider — "OK · 1046 ms · Model 'gemini-3.5-flash-lite' is
//! available." plus a clickable "Models your key can use" list — while AURA's test
//! only checked that *a key existed* and never listed a single model. The user's
//! demand — the models must come up in all three
//! (Gemini, Groq, OpenRouter).
//!
//! Everything here runs in the Rust host with reqwest:
//! * no CORS problems (the webview could not call Groq/Tavily directly);
//! * the API key is read from the OS keyring and NEVER reaches the webview;
//! * every reply has the exact shape the settings Test button renders:
//!   { ok, latency_ms, detail, error, live_models, models_error }.
//!
//! Providers: "nemotron" (the reasoning-brain slot; key stored as the Gemini key),
//! "groq", "openrouter" (OpenAI-compatible /models + 1-token chat fallback,
//! exactly like the reference app's ModelClient.health), "tavily" (real search), and
//! "geminiLive" (paginated v1beta/models filtered to bidiGenerateContent —
//! the live WebSocket session itself is opened by the webview afterwards, using
//! the existing minted-token path, so this command only proves key + list + model).
use std::time::Instant;

use serde_json::{json, Value};

use crate::provider_credentials;

const DEFAULT_NEMOTRON_BASE: &str = "https://generativelanguage.googleapis.com/v1beta/openai";
const DEFAULT_GROQ_BASE: &str = "https://api.groq.com/openai/v1";
const DEFAULT_OPENROUTER_BASE: &str = "https://openrouter.ai/api/v1";
const GOOGLE_MODELS_URL: &str = "https://generativelanguage.googleapis.com/v1beta/models";
const TAVILY_SEARCH_URL: &str = "https://api.tavily.com/search";

fn http_client(timeout_s: u64) -> Result<reqwest::Client, String> {
    reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(std::time::Duration::from_secs(timeout_s))
        .build()
        .map_err(|_| "E_PROVIDER_TEST".to_string())
}

fn reply(
    ok: bool,
    latency_ms: u128,
    detail: Option<String>,
    error: Option<String>,
    live_models: Option<Vec<String>>,
    models_error: Option<String>,
) -> Value {
    json!({
        "ok": ok,
        "latency_ms": latency_ms,
        "detail": detail,
        "error": error,
        "live_models": live_models,
        "models_error": models_error,
    })
}

async fn stored_key(account: &str) -> Result<Option<String>, String> {
    let account = account.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        // stored_api_key returns Option<Zeroizing<String>> — flatten it to a
        // plain owned String that this test owns and drops (never logged).
        provider_credentials::stored_api_key(&account).map(|z| z.to_string())
    })
    .await
    .map_err(|_| "E_CREDENTIAL_STORE".to_string())
}

fn auth_error(status: u16) -> String {
    match status {
        401 | 403 => format!(
            "The provider rejected the API key (HTTP {status}). Check the key and try again."
        ),
        _ => format!("The provider returned HTTP {status}."),
    }
}

fn network_error(e: reqwest::Error) -> String {
    if e.is_timeout() {
        "The provider timed out (no answer in 20s). Check the network and try again.".to_string()
    } else {
        "The provider could not be reached (network error). Check the internet connection."
            .to_string()
    }
}

fn sorted_models(mut ids: Vec<String>, free_first: bool, cap: usize) -> Vec<String> {
    if free_first {
        ids.sort_by_key(|id| (!id.ends_with(":free"), id.clone()));
    } else {
        ids.sort();
    }
    ids.dedup();
    ids.truncate(cap);
    ids
}

/// The reference ModelClient.health flow, per OpenAI-compatible provider:
/// list /models, verify the configured model is listed, and (for gateways that
/// do not expose /models) fall back to a 1-token chat probe.
async fn openai_compat_test(
    provider: &str,
    endpoint: String,
    model_id: String,
    key_account: &str,
    default_base: &str,
    free_first: bool,
) -> Result<Value, String> {
    let t0 = Instant::now();
    let ms = |t: Instant| t.elapsed().as_millis();
    let key = match stored_key(key_account).await? {
        Some(k) if !k.trim().is_empty() => k,
        _ => {
            return Ok(reply(
                false,
                ms(t0),
                None,
                Some("API key is not set. Paste the key and press SAVE first.".into()),
                None,
                None,
            ))
        }
    };
    let base = {
        let trimmed = endpoint.trim().trim_end_matches('/').to_string();
        if trimmed.is_empty() {
            default_base.to_string()
        } else {
            trimmed
        }
    };
    let model = model_id.trim().to_string();
    let client = http_client(20)?;
    let auth = format!("Bearer {}", key.trim());

    // OpenRouter: prove the key itself is valid first (its /models list is public).
    if provider == "openrouter" {
        match client
            .get(format!("{base}/auth/key"))
            .header("Authorization", auth.as_str())
            .send()
            .await
        {
            Ok(r) if r.status().is_success() => {}
            Ok(r) => {
                return Ok(reply(
                    false,
                    ms(t0),
                    None,
                    Some(auth_error(r.status().as_u16())),
                    None,
                    None,
                ))
            }
            Err(e) => {
                return Ok(reply(
                    false,
                    ms(t0),
                    None,
                    Some(network_error(e)),
                    None,
                    None,
                ))
            }
        }
    }

    let models_url = format!("{base}/models");
    let response = client
        .get(&models_url)
        .header("Authorization", auth.as_str())
        .send()
        .await;
    let ids: Vec<String> = match response {
        Ok(r) if r.status().is_success() => {
            let body: Value = r.json().await.unwrap_or(Value::Null);
            let mut out = Vec::new();
            if let Some(items) = body.get("data").and_then(Value::as_array) {
                for item in items {
                    if let Some(id) = item.get("id").and_then(Value::as_str) {
                        if !id.is_empty() {
                            out.push(id.to_string());
                        }
                    }
                }
            }
            sorted_models(out, free_first, 80)
        }
        Ok(r) if r.status().as_u16() == 404 && !model.is_empty() => {
            // Some gateways do not expose /models (the reference app hit this too):
            // prove the model with a 1-token chat instead.
            let probe = json!({
                "model": model,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
            });
            match client
                .post(format!("{base}/chat/completions"))
                .header("Authorization", auth.as_str())
                .json(&probe)
                .send()
                .await
            {
                Ok(c) if c.status().is_success() => {
                    return Ok(reply(
                        true,
                        ms(t0),
                        Some(format!("Model '{model}' is available.")),
                        None,
                        Some(vec![model.clone()]),
                        None,
                    ));
                }
                Ok(c) => {
                    return Ok(reply(
                        false,
                        ms(t0),
                        None,
                        Some(auth_error(c.status().as_u16())),
                        None,
                        None,
                    ))
                }
                Err(e) => {
                    return Ok(reply(
                        false,
                        ms(t0),
                        None,
                        Some(network_error(e)),
                        None,
                        None,
                    ))
                }
            }
        }
        Ok(r) => {
            let status = r.status().as_u16();
            return Ok(reply(
                false,
                ms(t0),
                None,
                Some(auth_error(status)),
                None,
                None,
            ));
        }
        Err(e) => {
            return Ok(reply(
                false,
                ms(t0),
                None,
                Some(network_error(e)),
                None,
                None,
            ))
        }
    };

    if ids.is_empty() {
        return Ok(reply(
            false,
            ms(t0),
            None,
            Some("The provider lists no models for this key.".into()),
            Some(ids),
            None,
        ));
    }
    if model.is_empty() {
        return Ok(reply(
            false,
            ms(t0),
            None,
            Some("Model ID is not set. Pick one of the models below.".into()),
            Some(ids),
            None,
        ));
    }
    if ids.iter().any(|id| id == &model) {
        Ok(reply(
            true,
            ms(t0),
            Some(format!("Model '{model}' is available.")),
            None,
            Some(ids),
            None,
        ))
    } else {
        Ok(reply(
            false,
            ms(t0),
            None,
            Some(format!(
                "Model ID '{model}' is not listed by the provider. Pick one of the models below."
            )),
            Some(ids),
            None,
        ))
    }
}

/// The reference list_live_models: paginated v1beta/models, filtered to the ones that
/// support bidiGenerateContent (the Gemini Live protocol), with the reference app's exact
/// auth-failure wording.
async fn gemini_live_models_test(model_id: String) -> Result<Value, String> {
    let t0 = Instant::now();
    let ms = |t: Instant| t.elapsed().as_millis();
    let key = match stored_key("gemini").await? {
        Some(k) if !k.trim().is_empty() => k,
        _ => {
            return Ok(reply(
                false,
                ms(t0),
                None,
                Some("Gemini Live API key is not set.".into()),
                None,
                None,
            ))
        }
    };
    let client = http_client(20)?;
    let mut live: Vec<String> = Vec::new();
    let mut page_token: Option<String> = None;
    for _ in 0..10 {
        let mut url = format!("{GOOGLE_MODELS_URL}?pageSize=200");
        if let Some(token) = &page_token {
            url.push_str(&format!("&pageToken={token}"));
        }
        let response = client
            .get(&url)
            .header("x-goog-api-key", key.trim())
            .send()
            .await;
        let response = match response {
            Ok(r) => r,
            Err(e) => {
                return Ok(reply(
                    false,
                    ms(t0),
                    None,
                    Some(network_error(e)),
                    None,
                    None,
                ))
            }
        };
        let status = response.status().as_u16();
        if status != 200 {
            let message = match status {
                400 => "Google rejected the key as invalid (HTTP 400).".to_string(),
                401 => "Google says the key is not authenticated (HTTP 401).".to_string(),
                403 => "The key is not allowed to use the Gemini API (HTTP 403) — enable the Generative Language API for its project.".to_string(),
                _ => format!("Google returned HTTP {status}."),
            };
            return Ok(reply(false, ms(t0), None, Some(message), None, None));
        }
        let body: Value = response.json().await.unwrap_or(Value::Null);
        if let Some(models) = body.get("models").and_then(Value::as_array) {
            for model in models {
                let supports_live = model
                    .get("supportedGenerationMethods")
                    .and_then(Value::as_array)
                    .map(|methods| {
                        methods
                            .iter()
                            .any(|m| m.as_str() == Some("bidiGenerateContent"))
                    })
                    .unwrap_or(false);
                if !supports_live {
                    continue;
                }
                if let Some(name) = model.get("name").and_then(Value::as_str) {
                    let bare = name.rsplit('/').next().unwrap_or(name).to_string();
                    if !bare.is_empty() {
                        live.push(bare);
                    }
                }
            }
        }
        page_token = body
            .get("nextPageToken")
            .and_then(Value::as_str)
            .map(str::to_string);
        if page_token.is_none() {
            break;
        }
    }
    let live = sorted_models(live, false, 120);
    if live.is_empty() {
        return Ok(reply(
            false,
            ms(t0),
            None,
            Some("Your key lists no Live-capable models.".into()),
            Some(live),
            None,
        ));
    }
    let model = model_id.trim().to_string();
    if model.is_empty() {
        return Ok(reply(
            false,
            ms(t0),
            None,
            Some("Live model ID is not set. Pick one of the models below.".into()),
            Some(live),
            None,
        ));
    }
    if live.iter().any(|m| m == &model) {
        // The live WebSocket session itself is opened by the webview next
        // (minted one-use token) — this reply proves key + list + model.
        Ok(reply(
            true,
            ms(t0),
            Some(format!("Model '{model}' is available.")),
            None,
            Some(live),
            None,
        ))
    } else {
        Ok(reply(
            false,
            ms(t0),
            None,
            Some(format!(
                "'{model}' is not a Live model available to your key. Choose one below."
            )),
            Some(live),
            None,
        ))
    }
}

/// The reference tavily test: one real search.
async fn tavily_test() -> Result<Value, String> {
    let t0 = Instant::now();
    let ms = |t: Instant| t.elapsed().as_millis();
    let key = match stored_key("tavily").await? {
        Some(k) if !k.trim().is_empty() => k,
        _ => {
            return Ok(reply(
                false,
                ms(t0),
                None,
                Some("Tavily API key is not set.".into()),
                None,
                None,
            ))
        }
    };
    let client = http_client(20)?;
    let body = json!({"query": "test", "max_results": 1});
    match client
        .post(TAVILY_SEARCH_URL)
        .header("Authorization", format!("Bearer {}", key.trim()))
        .json(&body)
        .send()
        .await
    {
        Ok(r) if r.status().is_success() => {
            let parsed: Value = r.json().await.unwrap_or(Value::Null);
            let n = parsed
                .get("results")
                .and_then(Value::as_array)
                .map(Vec::len)
                .unwrap_or(0);
            Ok(reply(
                true,
                ms(t0),
                Some(format!("Search returned {n} result(s).")),
                None,
                None,
                None,
            ))
        }
        Ok(r) if matches!(r.status().as_u16(), 401 | 403) => Ok(reply(
            false,
            ms(t0),
            None,
            Some(format!(
                "Tavily rejected the API key (HTTP {}).",
                r.status().as_u16()
            )),
            None,
            None,
        )),
        Ok(r) => Ok(reply(
            false,
            ms(t0),
            None,
            Some(format!("Tavily returned HTTP {}.", r.status().as_u16())),
            None,
            None,
        )),
        Err(e) => Ok(reply(
            false,
            ms(t0),
            None,
            Some(network_error(e)),
            None,
            None,
        )),
    }
}

/// v11.0 — internet research runs through OpenRouter now (the user's call:
/// "Tavily recharch er jaygay openrouter er API boasate cai mane internet
/// recharch ta openrouter samlabe"). This proves the exact path the runtime
/// uses: a real web search with the saved OpenRouter key — server tool first,
/// the documented web-plugin fallback second.
async fn research_test() -> Result<Value, String> {
    let t0 = Instant::now();
    let ms = |t: Instant| t.elapsed().as_millis();
    let key = match stored_key("openrouter").await? {
        Some(k) if !k.trim().is_empty() => k,
        _ => return Ok(reply(
            false,
            ms(t0),
            None,
            Some(
                "OpenRouter key is not set — Settings → Providers → OpenRouter card, add a key."
                    .into(),
            ),
            None,
            None,
        )),
    };
    let client = http_client(45)?;
    let auth = format!("Bearer {}", key.trim());
    let prompt = "Search the web and answer with one cited source: AURA connection test";
    let shapes = [
        json!({
            "model": "openrouter/auto",
            "messages": [{"role": "user", "content": prompt}],
            "tools": [{"type": "openrouter:web_search", "parameters": {"max_results": 1}}],
            "max_tokens": 300,
        }),
        json!({
            "model": "openrouter/auto",
            "messages": [{"role": "user", "content": prompt}],
            "plugins": [{"id": "web", "max_results": 1}],
            "max_tokens": 300,
        }),
    ];
    let mut last_error: Option<String> = None;
    for body in shapes {
        match client
            .post("https://openrouter.ai/api/v1/chat/completions")
            .header("Authorization", auth.as_str())
            .json(&body)
            .send()
            .await
        {
            Ok(r) if r.status().is_success() => {
                let parsed: Value = r.json().await.unwrap_or(Value::Null);
                let message = &parsed["choices"][0]["message"];
                let sources = message["annotations"].as_array().map(Vec::len).unwrap_or(0);
                let answered = message["content"]
                    .as_str()
                    .map(|t| !t.trim().is_empty())
                    .unwrap_or(false);
                let detail = if sources > 0 {
                    format!("Web search returned {sources} source(s).")
                } else if answered {
                    "Web search answered (no cited sources returned).".to_string()
                } else {
                    "OpenRouter answered without content.".to_string()
                };
                return Ok(reply(true, ms(t0), Some(detail), None, None, None));
            }
            Ok(r) if matches!(r.status().as_u16(), 401 | 403) => {
                return Ok(reply(
                    false,
                    ms(t0),
                    None,
                    Some(format!(
                        "OpenRouter rejected the API key (HTTP {}).",
                        r.status().as_u16()
                    )),
                    None,
                    None,
                ));
            }
            Ok(r) => {
                last_error = Some(format!("OpenRouter returned HTTP {}.", r.status().as_u16()));
            }
            Err(e) => {
                last_error = Some(network_error(e));
            }
        }
    }
    Ok(reply(
        false,
        ms(t0),
        None,
        Some(last_error.unwrap_or_else(|| "OpenRouter web search failed.".to_string())),
        None,
        None,
    ))
}

/// One door for the Settings → Providers "Test connection" button.
///
/// `endpoint` and `model_id` come straight from the fields on screen (unsaved
/// edits included) — the API key never leaves the OS credential store.
#[tauri::command]
pub async fn provider_connection_test(
    provider: String,
    endpoint: Option<String>,
    model_id: Option<String>,
) -> Result<Value, String> {
    let endpoint = endpoint.unwrap_or_default();
    let model_id = model_id.unwrap_or_default();
    match provider.as_str() {
        // The reasoning-brain slot. Its key lives in the Gemini keyring entry
        // (historical mapping: the settings UI saves it through /provider/credential).
        "nemotron" => {
            openai_compat_test(
                "nemotron",
                endpoint,
                model_id,
                "gemini",
                DEFAULT_NEMOTRON_BASE,
                false,
            )
            .await
        }
        "groq" => {
            openai_compat_test("groq", endpoint, model_id, "groq", DEFAULT_GROQ_BASE, false).await
        }
        "openrouter" => {
            openai_compat_test(
                "openrouter",
                endpoint,
                model_id,
                "openrouter",
                DEFAULT_OPENROUTER_BASE,
                true,
            )
            .await
        }
        "geminiLive" => gemini_live_models_test(model_id).await,
        "tavily" => tavily_test().await,
        "research" => research_test().await,
        _ => Ok(reply(
            false,
            0,
            None,
            Some("Unknown provider.".into()),
            None,
            None,
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn model_lists_sort_free_first_and_stay_bounded() {
        let ids = vec![
            "openai/gpt-oss-20b:free".to_string(),
            "meta/llama-3.3-70b".to_string(),
            "google/gemma-3-27b:free".to_string(),
        ];
        let sorted = sorted_models(ids, true, 80);
        assert!(sorted[0].ends_with(":free"));
        assert!(sorted[1].ends_with(":free"));
        assert_eq!(sorted[2], "meta/llama-3.3-70b");
    }

    #[test]
    fn non_free_first_lists_are_alphabetical_and_deduped() {
        let ids = vec!["b".to_string(), "a".to_string(), "b".to_string()];
        assert_eq!(
            sorted_models(ids, false, 80),
            vec!["a".to_string(), "b".to_string()]
        );
    }

    #[test]
    fn reply_shape_is_stable_for_the_settings_button() {
        let r = reply(
            true,
            42,
            Some("Model 'x' is available.".into()),
            None,
            Some(vec!["x".into()]),
            None,
        );
        assert_eq!(r["ok"], json!(true));
        assert_eq!(r["latency_ms"], json!(42));
        assert_eq!(r["live_models"], json!(["x"]));
        assert!(r.get("error").is_some());
        assert!(r.get("models_error").is_some());
    }
}
