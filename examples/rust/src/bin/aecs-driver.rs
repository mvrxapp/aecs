//! Conformance driver for the example Rust implementation.
//! Protocol: specs/conformance/DRIVER.md. One JSON request per line on stdin, one JSON
//! response per line on stdout.

use std::io::{BufRead, BufWriter, Write};

use aecs_example::{content, dates, normalize, threading};
use base64::Engine as _;
use serde_json::{json, Value};

fn text(request: &Value, key: &str) -> Option<String> {
    request.get(key).and_then(Value::as_str).map(str::to_string)
}

/// The addr-spec in a `from` value: inside angle brackets when present.
fn addr_spec(from: &str) -> &str {
    match (from.rfind('<'), from.rfind('>')) {
        (Some(start), Some(end)) if end > start => from[start + 1..end].trim(),
        _ => from.trim(),
    }
}

fn handle(request: &Value) -> Value {
    match request.get("op").and_then(Value::as_str) {
        Some("threadId") => {
            let references: Vec<String> = request
                .get("references")
                .and_then(Value::as_array)
                .map(|items| {
                    items
                        .iter()
                        .filter_map(Value::as_str)
                        .flat_map(|item| threading::extract_ids(Some(item)))
                        .collect()
                })
                .unwrap_or_default();
            let message_id = text(request, "messageId");
            let in_reply_to = text(request, "inReplyTo");
            let from = text(request, "from");
            let subject = text(request, "subject");
            let (date, _) = dates::normalize_date(text(request, "date").as_deref());
            let (thread_id, source) = threading::thread_id(&threading::ThreadInput {
                message_id: message_id.as_deref(),
                in_reply_to: in_reply_to.as_deref(),
                references: &references,
                from_email: from.as_deref().map(addr_spec),
                subject: subject.as_deref(),
                date: date.as_deref(),
            });
            json!({ "threadId": thread_id, "threadIdSource": source.as_str() })
        }
        Some("extractIds") => {
            json!({ "ids": threading::extract_ids(text(request, "value").as_deref()) })
        }
        Some("date") => {
            let (date, timestamp) = dates::normalize_date(text(request, "value").as_deref());
            json!({ "metadataDate": date, "metadataTimestamp": timestamp })
        }
        Some("normalize") => {
            let Some(encoded) = text(request, "rawBase64") else {
                return json!({ "error": "rawBase64 is required" });
            };
            match base64::engine::general_purpose::STANDARD.decode(encoded.trim()) {
                Ok(raw) => match serde_json::to_value(normalize(&raw)) {
                    Ok(email) => json!({ "email": email }),
                    Err(error) => json!({ "error": error.to_string() }),
                },
                Err(error) => json!({ "error": format!("rawBase64 is not base64: {error}") }),
            }
        }
        Some("clean") => {
            let Some(body) = text(request, "text") else {
                return json!({ "clean": null, "forAI": null });
            };
            let cleaned = content::clean(&body);
            let for_ai =
                content::derive_for_ai(Some(&cleaned.clean), content::DEFAULT_FOR_AI_MAX_CHARS);
            json!({
                "clean": cleaned.clean,
                "forAI": for_ai.for_ai,
                "cleanFallback": cleaned.fallback,
                "forAITruncated": for_ai.truncated,
            })
        }
        _ => json!({ "unsupported": true }),
    }
}

fn respond(line: &str) -> Value {
    let request: Value = match serde_json::from_str(line) {
        Ok(request) => request,
        Err(error) => return json!({ "error": format!("invalid JSON: {error}") }),
    };
    std::panic::catch_unwind(|| handle(&request))
        .unwrap_or_else(|_| json!({ "error": "the driver panicked on this request" }))
}

fn main() {
    let stdin = std::io::stdin();
    let mut out = BufWriter::new(std::io::stdout().lock());
    for line in stdin.lock().lines() {
        let Ok(line) = line else {
            break;
        };
        if line.trim().is_empty() {
            continue;
        }
        let response = respond(&line);
        if writeln!(out, "{response}")
            .and_then(|()| out.flush())
            .is_err()
        {
            break;
        }
    }
}
