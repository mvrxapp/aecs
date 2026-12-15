#!/usr/bin/env node
// Run the AECS-1 conformance fixtures against any driver (specs/conformance/DRIVER.md).
// Usage: node conformance/run.mjs -- <driver command...>
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readdir, readFile } from "node:fs/promises";

const FIXTURES = new URL("../specs/conformance/", import.meta.url);
const separator = process.argv.indexOf("--");
const command = separator >= 0 ? process.argv.slice(separator + 1) : process.argv.slice(2);
if (command.length === 0) {
  console.error("usage: node conformance/run.mjs -- <driver command...>");
  process.exit(2);
}

const driver = spawn(command[0], command.slice(1), { stdio: ["pipe", "pipe", "inherit"] });
// Responses are split on LF only (DRIVER.md): U+2028 and U+2029 are not line ends here.
const lines = [];
const waiting = [];
let pending = "";
let ended = false;
driver.stdout.setEncoding("utf8");
driver.stdout.on("data", (chunk) => {
  pending += chunk;
  let end;
  while ((end = pending.indexOf("\n")) >= 0) {
    const line = pending.slice(0, end).replace(/\r$/, "");
    pending = pending.slice(end + 1);
    if (waiting.length) waiting.shift().resolve(line);
    else lines.push(line);
  }
});
driver.stdout.on("end", () => {
  ended = true;
  for (const waiter of waiting.splice(0)) waiter.reject(new Error("driver exited early"));
});
function nextLine() {
  if (lines.length) return Promise.resolve(lines.shift());
  if (ended) return Promise.reject(new Error("driver exited early"));
  return new Promise((resolve, reject) => waiting.push({ resolve, reject }));
}
async function ask(request) {
  driver.stdin.write(`${JSON.stringify(request)}\n`);
  return JSON.parse(await nextLine());
}

const results = { pass: 0, fail: 0, unclaimed: 0 };
function record(label, response, problems) {
  if (response?.unsupported) {
    results.unclaimed += 1;
    console.log(`[--] ${label} (not claimed)`);
  } else if (response?.error) {
    results.fail += 1;
    console.log(`[FAIL] ${label}: driver error: ${response.error}`);
  } else if (problems.length) {
    results.fail += 1;
    console.log(`[FAIL] ${label}`);
    for (const problem of problems) console.log(`    ${problem}`);
  } else {
    results.pass += 1;
    console.log(`[ok] ${label}`);
  }
}
/** Deep equality that ignores the order of object keys. */
const canonical = (value) =>
  Array.isArray(value)
    ? value.map(canonical)
    : value && typeof value === "object"
      ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]))
      : value;
const same = (a, b) => JSON.stringify(canonical(a)) === JSON.stringify(canonical(b));
function compare(got, want, keys) {
  return keys
    .filter((key) => key in want && !same(got?.[key], want[key]))
    .map((key) => `${key}: got=${JSON.stringify(got?.[key])} want=${JSON.stringify(want[key])}`);
}
async function fixtures(dir) {
  const url = new URL(`${dir}/`, FIXTURES);
  const names = (await readdir(url)).filter((name) => name.endsWith(".json")).sort();
  return Promise.all(names.map(async (name) => [name, JSON.parse(await readFile(new URL(name, url), "utf8"))]));
}

for (const [name, fixture] of await fixtures("fixtures")) {
  const thread = await ask({ op: "threadId", ...fixture.input });
  record(`fixtures/${name} threadId`, thread, compare(thread, fixture.expected, ["threadId"]));
  const date = await ask({ op: "date", value: fixture.input.date });
  record(`fixtures/${name} date`, date, compare(date, fixture.expected, ["metadataDate", "metadataTimestamp"]));
}

for (const [name, fixture] of await fixtures("references")) {
  for (const testCase of fixture.cases) {
    const input = testCase.input;
    const refs = await ask({ op: "extractIds", value: input.references ?? null });
    const irt = await ask({ op: "extractIds", value: input.inReplyTo ?? null });
    const extracted = { references: refs.ids, inReplyTo: irt.ids?.[0] ?? null };
    record(`references/${name} ${testCase.name} extract`, refs.unsupported ? refs : irt,
      compare(extracted, testCase.expected, ["references", "inReplyTo"]));
    const thread = await ask({
      op: "threadId",
      messageId: input.messageId ?? null,
      inReplyTo: input.inReplyTo ?? null,
      references: refs.ids ?? [],
      from: input.from ?? null,
      subject: input.subject ?? null,
      date: input.date ?? null,
    });
    record(`references/${name} ${testCase.name} threadId`, thread,
      compare(thread, testCase.expected, ["threadId", "threadIdSource"]));
  }
}

for (const [name, fixture] of await fixtures("dates")) {
  for (const testCase of fixture.cases) {
    const date = await ask({ op: "date", value: testCase.input });
    record(`dates/${name} ${testCase.name}`, date, compare(date, testCase, ["metadataDate", "metadataTimestamp"]));
  }
}

for (const [name, fixture] of await fixtures("messages")) {
  const response = await ask({ op: "normalize", rawBase64: fixture.input.rawBase64 });
  const email = response.email;
  const got = email && {
    messageId: email.messageId,
    threadId: email.threadId,
    threadIdSource: email.thread?.threadIdSource,
    rawFull: email.content?.rawFull,
    rawFullEncoding: email.content?.rawFullEncoding ?? "utf8",
    metadataFrom: email.metadata?.from ?? null,
    metadataSubject: email.metadata?.subject ?? null,
    metadataDate: email.metadata?.date ?? null,
    metadataTimestamp: email.metadata?.timestamp ?? null,
    contentHtml: email.content?.html ?? null,
  };
  const problems = compare(got, fixture.expected, [
    "messageId", "threadId", "threadIdSource", "rawFull", "rawFullEncoding", "metadataFrom",
    "metadataSubject", "metadataDate", "metadataTimestamp", "contentHtml",
  ]);
  for (const warning of fixture.expected.warningsExclude ?? []) {
    if (email?.processing?.warnings?.includes(warning)) problems.push(`warnings: unexpected ${warning}`);
  }
  for (const warning of fixture.expected.warningsInclude ?? []) {
    if (!email?.processing?.warnings?.includes(warning)) problems.push(`warnings: missing ${warning}`);
  }
  const texts = {
    text: email?.content?.text ?? "",
    clean: email?.content?.clean ?? "",
    forAI: email?.content?.forAI ?? "",
  };
  for (const needle of fixture.expected.textMustContain ?? []) {
    if (!texts.text.includes(needle)) problems.push(`text lacks: ${needle}`);
  }
  for (const needle of fixture.expected.textMustNotContain ?? []) {
    for (const [field, value] of Object.entries(texts)) {
      if (value.includes(needle)) problems.push(`${field} keeps: ${needle}`);
    }
  }
  if (email) problems.push(...schemaProblems(email));
  record(`messages/${name}`, response, problems);
}

/** Check a whole object against the JSON Schema with Python's jsonschema, when it is installed. */
function schemaProblems(email) {
  const schemaPath = fileURLToPath(new URL("schema/normalized-email.schema.json", FIXTURES));
  const script = [
    "import json, sys",
    "try:\n    import jsonschema\nexcept ImportError:\n    print('SKIP'); sys.exit(0)",
    "schema = json.load(open(sys.argv[1]))",
    "errors = list(jsonschema.Draft202012Validator(schema).iter_errors(json.load(sys.stdin)))",
    "print('\\n'.join(f'schema: {e.json_path}: {e.message}' for e in errors))",
  ].join("\n");
  const result = spawnSync("python3", ["-I", "-c", script, schemaPath], { input: JSON.stringify(email), encoding: "utf8" });
  if (result.error || result.status !== 0) return [];
  const out = result.stdout.trim();
  if (out === "SKIP") {
    if (!schemaProblems.warned) console.log("(schema check skipped: python3 jsonschema not installed)");
    schemaProblems.warned = true;
    return [];
  }
  return out ? out.split("\n") : [];
}

for (const [name, fixture] of await fixtures("content")) {
  const response = await ask({ op: "clean", text: fixture.input.text });
  const want = fixture.expected;
  const clean = response.clean ?? "";
  const problems = [];
  if (want.nonEmpty && !clean.trim()) problems.push("clean is empty");
  for (const needle of want.mustContain ?? []) if (!clean.includes(needle)) problems.push(`clean lacks: ${needle}`);
  for (const needle of want.mustNotContain ?? []) if (clean.includes(needle)) problems.push(`clean keeps: ${needle}`);
  record(`content/${name}`, response, problems);
}

driver.stdin.end();
console.log(`\n${results.pass} passed, ${results.fail} failed, ${results.unclaimed} not claimed`);
process.exit(results.fail ? 1 : 0);
