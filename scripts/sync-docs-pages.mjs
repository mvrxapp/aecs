#!/usr/bin/env node
// Renders the AECS documents in specs/ and guides/ into the Starlight docs site
// (docs/src/content/docs/). Split documents get one page per top-level "## " heading,
// plus a leading overview page for the preamble. Single documents get one page.
//
// The sources use links that work on GitHub: in-document anchors (#43-content) and
// relative paths (../specs/AECS-1-ai-email-consumption.md#43-content). This script
// rewrites them to docs-site URLs: anchors to the page that holds the heading, links
// between rendered documents to their pages, and any other relative link to the file on
// GitHub. The sources stay the single source of truth; re-run this script (do not edit
// the generated pages) whenever they change.
//
// Usage: node scripts/sync-docs-pages.mjs

import { readFileSync, writeFileSync, mkdirSync, rmSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(scriptDir, "..");
const docsRoot = path.join(repoRoot, "docs", "src", "content", "docs");
const SITE_BASE = "/aecs-1";
const GITHUB_BLOB = "https://github.com/owenob1/aecs-1/blob/main";

const DOCUMENTS = [
  { source: "specs/AECS-1-ai-email-consumption.md", dest: "specs/aecs-1", split: true },
  { source: "specs/AECS-ANN-1-annotations.md", dest: "specs/aecs-ann-1", split: false },
  { source: "specs/AECS-PROFILES-1-consumer-profiles.md", dest: "specs/aecs-profiles-1", split: false },
  { source: "guides/typescript-sdk-and-cloudflare.md", dest: "guides/typescript-sdk", split: true },
  { source: "guides/storage.md", dest: "guides/storage", split: false },
];

// Outputs earlier versions of this script produced. Removed if still present.
const STALE = ["specs/aecs-1.md", "specs/aecs-sdk-1.md", "specs/aecs-sdk-1"];

function yamlEscape(value) {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

// Page file slugs: lowercase ASCII words, numeric prefix dropped.
function pageSlug(heading) {
  return heading
    .replace(/^\d+\.\s*/, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

// Heading anchors as GitHub and Starlight (github-slugger) make them.
function anchorSlug(heading) {
  return heading
    .replace(/`/g, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}\p{Pc}\- ]/gu, "")
    .replace(/ /g, "-");
}

function headingsOf(body) {
  const out = [];
  let fenced = false;
  for (const line of body.split("\n")) {
    if (/^```/.test(line)) fenced = !fenced;
    if (fenced) continue;
    const match = line.match(/^(#{2,6}) (.+)$/);
    if (match) out.push({ level: match[1].length, text: match[2] });
  }
  return out;
}

function splitIntoSections(body, split) {
  const lines = body.split("\n");
  if (!split) {
    const titleLine = lines.findIndex((line) => /^# /.test(line));
    const title = titleLine >= 0 ? lines[titleLine].slice(2) : "Untitled";
    const rest = titleLine >= 0 ? lines.slice(titleLine + 1) : lines;
    return [{ title, file: null, body: rest.join("\n") }];
  }
  const starts = [];
  let fenced = false;
  lines.forEach((line, i) => {
    if (/^```/.test(line)) fenced = !fenced;
    const match = !fenced && line.match(/^## (.+)$/);
    if (match) starts.push({ line: i, heading: match[1] });
  });
  const sections = [
    { title: "Overview", slug: "overview", body: lines.slice(0, starts[0]?.line ?? lines.length).join("\n") },
  ];
  starts.forEach(({ line, heading }, i) => {
    const next = i + 1 < starts.length ? starts[i + 1].line : lines.length;
    sections.push({ title: heading, slug: pageSlug(heading), body: lines.slice(line + 1, next).join("\n") });
  });
  return sections.map((section, index) => ({
    ...section,
    file: `${String(index).padStart(2, "0")}-${section.slug}`,
  }));
}

function pageUrl(doc, section) {
  return section.file ? `${SITE_BASE}/${doc.dest}/${section.file}/` : `${SITE_BASE}/${doc.dest}/`;
}

// Builds, for each document, its sections and a map from anchor to URL.
function index(doc) {
  const source = readFileSync(path.join(repoRoot, doc.source), "utf8");
  const sections = splitIntoSections(source, doc.split);
  const anchors = new Map();
  for (const section of sections) {
    const url = pageUrl(doc, section);
    if (doc.split && section.title !== "Overview") anchors.set(anchorSlug(section.title), url);
    for (const heading of headingsOf(section.body)) {
      const slug = anchorSlug(heading.text);
      if (!anchors.has(slug)) anchors.set(slug, `${url}#${slug}`);
    }
  }
  return { ...doc, sections, anchors, firstUrl: pageUrl(doc, sections[0]) };
}

function rewriteLinks(text, doc, docsBySource) {
  return text.replace(/\]\(([^)\s]+)\)/g, (whole, target) => {
    if (/^[a-z]+:/i.test(target) || target.startsWith("/")) return whole;
    const [rel, anchor] = target.split("#");
    if (rel === "") {
      const url = doc.anchors.get(anchor);
      if (!url) throw new Error(`${doc.source}: no heading for #${anchor}`);
      return `](${url})`;
    }
    const resolved = path.relative(repoRoot, path.resolve(path.dirname(path.join(repoRoot, doc.source)), rel));
    const other = docsBySource.get(resolved);
    if (other) {
      if (!anchor) return `](${other.firstUrl})`;
      const url = other.anchors.get(anchor);
      if (!url) throw new Error(`${doc.source}: no heading for ${resolved}#${anchor}`);
      return `](${url})`;
    }
    return `](${GITHUB_BLOB}/${resolved}${anchor ? `#${anchor}` : ""})`;
  });
}

function main() {
  for (const stale of STALE) {
    const full = path.join(docsRoot, stale);
    if (existsSync(full)) {
      rmSync(full, { recursive: true, force: true });
      console.log(`[sync-docs] removed ${path.relative(repoRoot, full)}`);
    }
  }

  const docs = DOCUMENTS.map(index);
  const docsBySource = new Map(docs.map((doc) => [doc.source, doc]));

  for (const doc of docs) {
    const destDir = path.join(docsRoot, doc.dest);
    rmSync(destDir, { recursive: true, force: true });
    rmSync(`${destDir}.md`, { force: true });
    if (doc.split) mkdirSync(destDir, { recursive: true });
    else mkdirSync(path.dirname(destDir), { recursive: true });

    for (const section of doc.sections) {
      const dest = section.file ? path.join(destDir, `${section.file}.md`) : `${destDir}.md`;
      const body = rewriteLinks(section.body, doc, docsBySource);
      writeFileSync(dest, ["---", `title: "${yamlEscape(section.title)}"`, "---", "", body].join("\n"), "utf8");
    }
    console.log(`[sync-docs] wrote ${doc.sections.length} page(s) to ${path.relative(repoRoot, destDir)} from ${doc.source}`);
  }
}

main();
