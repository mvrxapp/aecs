//! Runs the repository's conformance runner against the built driver, and checks that the
//! driver answers bad requests with an error line instead of exiting.

use std::io::Write;

use base64::Engine as _;
use std::path::PathBuf;
use std::process::{Command, Stdio};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

/// "61 passed, 0 failed, 0 not claimed" as three numbers.
fn summary(stdout: &str) -> Option<(u32, u32, u32)> {
    let line = stdout.lines().rev().find(|l| l.contains(" passed, "))?;
    let numbers: Vec<u32> = line
        .split(|c: char| !c.is_ascii_digit())
        .filter(|s| !s.is_empty())
        .filter_map(|s| s.parse().ok())
        .collect();
    match numbers[..] {
        [passed, failed, unclaimed] => Some((passed, failed, unclaimed)),
        _ => None,
    }
}

#[test]
fn conformance_suite_passes_with_every_operation_claimed() {
    let output = Command::new("node")
        .arg("conformance/run.mjs")
        .arg("--")
        .arg(env!("CARGO_BIN_EXE_aecs-driver"))
        .current_dir(repo_root())
        .output()
        .expect("node (22 or later) is needed to run the conformance runner");
    let stdout = String::from_utf8_lossy(&output.stdout);
    let (passed, failed, unclaimed) =
        summary(&stdout).unwrap_or_else(|| panic!("no summary line in runner output:\n{stdout}"));
    assert_eq!(failed, 0, "conformance failures:\n{stdout}");
    assert_eq!(unclaimed, 0, "operations not claimed:\n{stdout}");
    assert!(passed > 0, "no fixtures ran:\n{stdout}");
    assert!(
        output.status.success(),
        "runner exited with {:?}:\n{stdout}",
        output.status
    );
    println!("conformance: {passed} passed, {failed} failed, {unclaimed} not claimed");
}

#[test]
fn driver_answers_every_line() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_aecs-driver"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .expect("driver starts");
    // DRIVER.md: a normalize failure (here an over-large header section, §4.3.2) is an
    // error line, never an object with identifiers from a truncated section.
    let oversized = format!(
        r#"{{"op":"normalize","rawBase64":"{}"}}"#,
        base64::engine::general_purpose::STANDARD.encode(format!(
            "Message-ID: <a@example.com>\r\nSubject: {}\r\n\r\nbody",
            "x".repeat(300_000)
        ))
    );
    let requests = [
        "not json",
        r#"{"op":"nope"}"#,
        r#"{"op":"normalize","rawBase64":"%%%"}"#,
        r#"{"op":"normalize"}"#,
        r#"{"op":"date","value":null}"#,
        r#"{"op":"extractIds","value":42}"#,
        r#"{"op":"threadId","references":[null, 3, "<a@b>"]}"#,
        r#"{"op":"clean","text":"> only quoted"}"#,
        r#"{"op":"normalize","rawBase64":""}"#,
        &oversized,
        r#"{"op":"threadId","from":null,"subject":"Notice","date":"Mon, 29 Jun 2026 09:15:00 +0800"}"#,
        r#"{"op":"threadId","subject":"Notice","date":"Mon, 29 Jun 2026 09:15:00 +0800"}"#,
        r#"{"op":"threadId","from":"A@Example.COM","subject":"Notice","date":"Mon, 29 Jun 2026 09:15:00 +0800"}"#,
        r#"{"op":"threadId","from":"a@example.com","subject":"Notice","date":"Mon, 29 Jun 2026 09:15:00 +0800"}"#,
        r#"{"op":"threadId","from":"A <a@example.com>","subject":"Notice","date":"Mon, 29 Jun 2026 09:15:00 +0800"}"#,
        r#"{"op":"threadId","references":["<a@example.com> <c@example.com>"],"inReplyTo":"<p@example.com>"}"#,
    ];
    {
        let stdin = child.stdin.as_mut().unwrap();
        for request in requests {
            writeln!(stdin, "{request}").unwrap();
        }
    }
    drop(child.stdin.take());
    let output = child.wait_with_output().unwrap();
    let lines: Vec<serde_json::Value> = String::from_utf8(output.stdout)
        .unwrap()
        .lines()
        .map(|l| serde_json::from_str(l).unwrap())
        .collect();
    assert_eq!(lines.len(), requests.len());
    assert!(lines[0]["error"].is_string());
    assert_eq!(lines[1]["unsupported"], true);
    assert!(lines[2]["error"].is_string());
    assert!(lines[3]["error"].is_string());
    assert_eq!(
        lines[4],
        serde_json::json!({"metadataDate": null, "metadataTimestamp": null})
    );
    assert_eq!(lines[5]["ids"], serde_json::json!([]));
    assert_eq!(lines[6]["threadId"], "a@b");
    assert_eq!(lines[7]["clean"], "> only quoted");
    assert_eq!(lines[7]["cleanFallback"], true);
    assert!(lines[8]["email"]["messageId"]
        .as_str()
        .unwrap()
        .starts_with("generated-"));
    assert!(lines[9]["error"].is_string());
    assert!(lines[9].get("email").is_none());
    // §4.2, §5.5: no mailbox in From hashes as "" (the from-no-mailbox fixture's value).
    assert_eq!(lines[10]["threadIdSource"], "fallback");
    assert_eq!(lines[10]["threadId"], lines[11]["threadId"]);
    assert_eq!(
        lines[11]["threadId"],
        "0206841e74bc1a87fd06b347dfeaac3ff58d6971c710f910f5236a975bf04cb2"
    );
    // `from` is the addr-spec, used as given: lowercased for the hash, never parsed as a
    // From header value.
    assert_eq!(lines[12]["threadId"], lines[13]["threadId"]);
    assert_ne!(lines[13]["threadId"], lines[14]["threadId"]);
    // Each `references` element is a whole header value: its Message-IDs are extracted.
    assert_eq!(lines[15]["threadId"], "a@example.com");
    assert_eq!(lines[15]["threadIdSource"], "references");
}
