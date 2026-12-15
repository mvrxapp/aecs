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

// Review round 6: parse5 departures from the HTML Standard that would show hidden text.
test("a table section end tag not in scope leaves a hidden row open", () => {
  for (const html of [
    "<table><tr hidden></tfoot><td>SECRET</td></tr></table>",
    "<table><tfoot><tr hidden></tbody><td>SECRET",
  ]) {
    const out = renderHtml(html);
    assert.ok(!out.text.includes("SECRET"), html);
    assert.equal(out.hidden, true, html);
  }
  assert.equal(renderHtml("<table><tbody><tr><td>A</td></tbody><tr><td>B</td></table>").text.replace(/\s+/g, " ").trim(), "A B");
});

test("search is a special element", () => {
  for (const html of ["<span><search hidden></span>SECRET", "<b><search hidden></b>SECRET", "<ul><li><search style=\"display:none\"><li>SECRET</li>"]) {
    const out = renderHtml(html);
    assert.ok(!out.text.includes("SECRET"), html);
    assert.equal(out.hidden, true, html);
  }
});
