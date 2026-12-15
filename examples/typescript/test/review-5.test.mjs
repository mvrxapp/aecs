// Review round 5: nested blockquote prefix cap and pending table text at a cut tag (AECS-1 §4.3.3).
import assert from "node:assert/strict";
import { test } from "node:test";
import { renderHtml, MAX_QUOTE_DEPTH } from "../dist/html.js";

test("blockquote prefix stops at the depth cap", () => {
  const deep = "<blockquote>".repeat(MAX_QUOTE_DEPTH + 40) + "x";
  assert.equal(renderHtml(deep).text, `${"> ".repeat(MAX_QUOTE_DEPTH)}x`);
});

test("nested blockquotes do not amplify the output", () => {
  const html = "<blockquote>".repeat(500) + "x<br>".repeat(20000);
  const started = performance.now();
  const { text } = renderHtml(html);
  assert.ok(text.length < html.length * 20, `text is ${text.length} characters`);
  assert.ok(performance.now() - started < 5000);
});

test("table text pending at a cut tag is kept", () => {
  for (const [html, want] of [
    ["<table>VISIBLE<select>x", "VISIBLE"],
    ["<table> Y <tr>Z<math>", "Y Z"],
    ["<table><tbody>X<template>", "X"],
  ]) {
    const out = renderHtml(html);
    assert.equal(out.text.replace(/\s+/g, " ").trim(), want, html);
    assert.equal(out.hidden, true, html);
  }
});
