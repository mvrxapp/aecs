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

fn handle(request: &Value) -> Value {
    match request.get("op").and_then(Value::as_str) {
        Some("threadId") => {
            // Each element is one whole `References` header value: its Message-IDs are
            // extracted (§5.2) and the results concatenated in element order.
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
            // `from` is the addr-spec of `metadata.from`, or null, used as given: rule 4
            // lowercases it (§5.5) but it is not parsed, unfolded or trimmed as a header.
            let from_email = text(request, "from");
            let subject = text(request, "subject");
            let (date, _) = dates::normalize_date(text(request, "date").as_deref());
            let (thread_id, source) = threading::thread_id(&threading::ThreadInput {
                message_id: message_id.as_deref(),
                in_reply_to: in_reply_to.as_deref(),
                references: &references,
                from_email: from_email.as_deref(),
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
                // A normalize failure (an over-large header section) is an error line,
                // as DRIVER.md asks of a driver that fails on a request.
                Ok(raw) => match normalize(&raw).map(serde_json::to_value) {
                    Ok(Ok(email)) => json!({ "email": email }),
                    Ok(Err(error)) => json!({ "error": error.to_string() }),
                    Err(error) => json!({ "error": format!("normalize failed: {error}") }),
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
