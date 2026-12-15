/**
 * Text rendering of an HTML body (AECS-1 §4.3.3). A small tokenizer and an element stack,
 * linear in the input: never a regular expression over the whole document.
 *
 * Content of head, title, style, script and template, comments, elements with the hidden
 * attribute and elements hidden by inline style (display:none, visibility:hidden,
 * font-size:0, opacity:0) is left out. `hidden` reports whether visible-looking text was
 * dropped because it was hidden, so the caller can add `hidden-content`; `truncated` reports
 * that rendering stopped at MAX_HTML_DEPTH, so the caller can add `body-truncated`.
 */

/**
 * Deepest element nesting tracked. Rendering stops at an element nested deeper: the rest of
 * the document is left out and the result is marked truncated (a limit, not hidden content).
 */
export const MAX_HTML_DEPTH = 512;

const SKIP = new Set(["head", "title", "style", "script", "template"]);
const RAW_TEXT = new Set(["script", "style", "title", "textarea", "xmp", "noembed", "noframes", "iframe"]);
/** Raw-text elements a browser does not display: treated as hidden content. */
const NOT_DISPLAYED = new Set(["noembed", "noframes", "iframe"]);
const VOID = new Set([
  "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr",
]);
const BLOCK = new Set([
  "address", "article", "aside", "blockquote", "caption", "center", "dd", "details", "dialog", "div", "dl", "dt",
  "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
  "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
]);
const PARAGRAPH = new Set(["p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre"]);
const HEAD_CONTENT = new Set(["title", "style", "script", "meta", "link", "base", "noscript", "template"]);
const IMPLICIT_CLOSE: Record<string, [Set<string>, Set<string>]> = {
  li: [new Set(["li"]), new Set(["ul", "ol"])],
  dt: [new Set(["dt", "dd"]), new Set(["dl"])],
  dd: [new Set(["dt", "dd"]), new Set(["dl"])],
  tr: [new Set(["tr", "td", "th"]), new Set(["table"])],
  td: [new Set(["td", "th"]), new Set(["tr", "table"])],
  th: [new Set(["td", "th"]), new Set(["tr", "table"])],
  option: [new Set(["option"]), new Set(["select"])],
};
type Attributes = Array<[string, string]>;

interface Open {
  tag: string;
  hides: boolean;
  rendered: boolean;
}

class Renderer {
  private stack: Open[] = [];
  private open = new Map<string, number>();
  private hiddenDepth = 0;
  hiddenText = false;
  /** Rendering stopped at MAX_HTML_DEPTH. */
  truncated = false;
  private lines: string[] = [];
  private current: string[] = [];
  private quoteDepth = 0;
  private pre = 0;
  private anchors: Array<[string, string[]]> = [];
  private overflow = false;

  // --- output ---
  private line(parts: string[]): string {
    const joined = parts.join("");
    return this.pre ? joined.trimEnd() : joined.trim();
  }

  private push(line: string): void {
    this.lines.push(this.quoteDepth ? "> ".repeat(this.quoteDepth) + line : line);
  }

  private flush(blankAfter = false): void {
    const line = this.line(this.current);
    this.current = [];
    if (line) this.push(line);
    if (blankAfter && !this.quoteDepth && this.lines.length && this.lines.at(-1) !== "") this.lines.push("");
  }

  private flushBreak(): void {
    // A <br> ends the line even when it is empty, so consecutive breaks keep a blank line.
    const line = this.line(this.current);
    this.current = [];
    if (line) this.push(line);
    else if (!this.quoteDepth) this.lines.push("");
  }

  private endsWithSpace(): boolean {
    for (let i = this.current.length - 1; i >= 0; i--) {
      const part = this.current[i]!;
      if (part) return part.endsWith(" ") || part.endsWith("\n");
    }
    return true;
  }

  private write(text: string): void {
    this.anchors.at(-1)?.[1].push(text);
    this.current.push(text);
  }

  // --- tree ---
  private closeTo(index: number): void {
    while (this.stack.length > index) {
      const { tag, hides, rendered } = this.stack.pop()!;
      this.open.set(tag, (this.open.get(tag) ?? 1) - 1);
      if (hides) this.hiddenDepth -= 1;
      if (rendered) this.endEffects(tag);
    }
  }

  /** Topmost open element in `closes` above any in `bounds`, or -1. */
  private find(closes: Set<string>, bounds: Set<string>): number {
    let any = false;
    for (const name of closes) if (this.open.get(name)) any = true;
    if (!any) return -1;
    for (let i = this.stack.length - 1; i >= 0; i--) {
      const name = this.stack[i]!.tag;
      if (closes.has(name)) return i;
      if (bounds.has(name)) return -1;
    }
    return -1;
  }

  private implicitClose(tag: string): void {
    if (this.open.get("head") && (tag === "body" || !HEAD_CONTENT.has(tag))) {
      this.closeTo(this.find(new Set(["head"]), new Set()));
    }
    const rule = IMPLICIT_CLOSE[tag];
    if (rule) {
      const index = this.find(rule[0], rule[1]);
      if (index >= 0) {
        this.closeTo(index);
        return;
      }
    }
    if (BLOCK.has(tag)) {
      const index = this.find(new Set(["p"]), BLOCK);
      if (index >= 0) this.closeTo(index);
    }
  }

  private startEffects(tag: string, attrs: Attributes): void {
    if (tag === "blockquote") {
      this.flush(true);
      this.quoteDepth += 1;
    } else if (BLOCK.has(tag)) this.flush(PARAGRAPH.has(tag));
    if (tag === "pre") this.pre += 1;
    if (tag === "a") {
      const href = attrs.find(([name]) => name === "href")?.[1] ?? "";
      this.anchors.push([href.trim(), []]);
    }
  }

  private endEffects(tag: string): void {
    if (tag === "a" && this.anchors.length) {
      const [href, parts] = this.anchors.pop()!;
      const visible = parts.join("").replace(/[ \t\n\r\f\v]+/g, " ").trim();
      if (
        visible &&
        /^https?:\/\//i.test(href) &&
        trimTrailingSlashes(visible) !== trimTrailingSlashes(href) &&
        !this.hiddenDepth
      ) {
        this.write(` <${href}>`);
      }
    }
    if (tag === "blockquote") {
      this.flush();
      this.quoteDepth = Math.max(0, this.quoteDepth - 1);
      this.flush(true);
    } else if (BLOCK.has(tag)) this.flush(PARAGRAPH.has(tag));
    if (tag === "pre" && this.pre) this.pre -= 1;
  }

  startTag(tag: string, attrs: Attributes): void {
    if (this.overflow) return;
    this.implicitClose(tag);
    const hides = SKIP.has(tag) || NOT_DISPLAYED.has(tag) || isHidden(attrs);
    if (VOID.has(tag)) {
      if (this.hiddenDepth || hides) return;
      if (tag === "br") this.flushBreak();
      else if (tag === "hr") this.flush(true);
      return;
    }
    if (this.stack.length >= MAX_HTML_DEPTH) {
      // Too deep to track: nothing after this point is rendered. That is a body limit.
      this.overflow = true;
      this.truncated = true;
      return;
    }
    if (hides) this.hiddenDepth += 1;
    const rendered = !this.hiddenDepth;
    this.stack.push({ tag, hides, rendered });
    this.open.set(tag, (this.open.get(tag) ?? 0) + 1);
    if (rendered) this.startEffects(tag, attrs);
  }

  endTag(tag: string): void {
    if (this.overflow) return;
    if (this.open.get(tag)) this.closeTo(this.find(new Set([tag]), new Set()));
  }

  data(text: string): void {
    if (this.overflow) return;
    if (this.hiddenDepth) {
      let inSkip = false;
      for (const name of SKIP) if (this.open.get(name)) inSkip = true;
      if (text.trim() && !inSkip) this.hiddenText = true;
      return;
    }
    if (this.pre) {
      text.replace(/\r\n?/g, "\n").split("\n").forEach((piece, index) => {
        if (index) this.flushBreak();
        this.write(piece);
      });
      return;
    }
    const collapsed = text.replace(/[ \t\n\r\f\v]+/g, " ");
    if (!collapsed.trim() && this.endsWithSpace()) return;
    this.write(collapsed);
  }

  finish(): string {
    this.closeTo(0);
    this.flush();
    const out: string[] = [];
    for (const raw of this.lines) {
      const line = raw.trimEnd();
      if (!line && (!out.length || !out.at(-1))) continue;
      out.push(line);
    }
    while (out.length && !out.at(-1)) out.pop();
    return out.join("\n");
  }
}

function isHidden(attrs: Attributes): boolean {
  return attrs.some(([name, value]) => name === "hidden" || (name === "style" && hiddenByStyle(value)));
}

/**
 * True when an inline style hides its element (AECS-1 §4.3.3). CSS comments are removed first
 * (`/*` to the next `*\/`, or to the end), so `/**\/display:none` and `display:none/* x *\/`
 * match. The rest is split into declarations on `;`, each at its first `:`; the name and the
 * value are trimmed of ASCII whitespace, and a trailing `!important` is removed from the value.
 * A scan and plain comparisons, so linear in the attribute.
 */
export function hiddenByStyle(style: string): boolean {
  for (const declaration of stripCssComments(style).split(";")) {
    const colon = declaration.indexOf(":");
    if (colon < 0) continue;
    const name = trimAscii(declaration.slice(0, colon)).toLowerCase();
    let value = trimAscii(declaration.slice(colon + 1)).toLowerCase();
    if (value.endsWith("!important")) value = trimAscii(value.slice(0, -"!important".length));
    if (name === "display" && value === "none") return true;
    if (name === "visibility" && value === "hidden") return true;
    if (name === "font-size" && FONT_SIZE_ZERO.test(value)) return true;
    if (name === "opacity" && OPACITY_ZERO.test(value)) return true;
  }
  return false;
}

/** Zero with any unit (SHOULD). Anchored, no nested quantifiers: linear. */
const FONT_SIZE_ZERO = /^0(?:\.0+)?[a-z%]*$/;
const OPACITY_ZERO = /^0(?:\.0+)?%?$/;

/** Remove CSS comments; an unterminated comment runs to the end. */
export function stripCssComments(style: string): string {
  let out = "";
  let pos = 0;
  for (;;) {
    const open = style.indexOf("/*", pos);
    if (open < 0) return out + style.slice(pos);
    out += style.slice(pos, open);
    const close = style.indexOf("*/", open + 2);
    if (close < 0) return out;
    pos = close + 2;
  }
}

/** Trim ASCII whitespace (tab, LF, FF, CR, space) from both ends. */
function trimAscii(value: string): string {
  const blank = (ch: string | undefined) => ch === " " || ch === "\t" || ch === "\n" || ch === "\f" || ch === "\r";
  let from = 0;
  let to = value.length;
  while (from < to && blank(value[from])) from++;
  while (to > from && blank(value[to - 1])) to--;
  return value.slice(from, to);
}

/** `value` without trailing slashes. A scan: `/\/+$/` is quadratic on many slash runs. */
function trimTrailingSlashes(value: string): string {
  let end = value.length;
  while (end > 0 && value[end - 1] === "/") end--;
  return value.slice(0, end);
}

const NAME_CHAR = /[^\s/>]/;

/**
 * Render HTML as text. Returns the text, whether hidden content was dropped and whether
 * rendering stopped at MAX_HTML_DEPTH. Never throws.
 */
export function renderHtml(html: string): { text: string; hidden: boolean; truncated: boolean } {
  const renderer = new Renderer();
  const length = html.length;
  let i = 0;
  let textStart = 0;
  const flushText = (end: number) => {
    if (end > textStart) renderer.data(decodeHtmlEntities(html.slice(textStart, end)));
  };
  while (i < length) {
    const lt = html.indexOf("<", i);
    if (lt < 0) break;
    const next = html[lt + 1] ?? "";
    if (html.startsWith("<!--", lt)) {
      flushText(lt);
      // As in browsers, "<!-->" and "<!--->" are complete (empty) comments; otherwise the
      // comment runs to the next "-->", or to the end of the document when there is none.
      if (html.startsWith("<!-->", lt)) i = lt + 5;
      else if (html.startsWith("<!--->", lt)) i = lt + 6;
      else {
        const close = html.indexOf("-->", lt + 4);
        i = close < 0 ? length : close + 3;
      }
      textStart = i;
      continue;
    }
    if (next === "!" || next === "?") {
      flushText(lt);
      const close = html.indexOf(">", lt + 2);
      i = textStart = close < 0 ? length : close + 1;
      continue;
    }
    const isEnd = next === "/";
    const nameStart = isEnd ? lt + 2 : lt + 1;
    if (!/[A-Za-z]/.test(html[nameStart] ?? "")) {
      i = lt + 1; // a lone "<" is text
      continue;
    }
    flushText(lt);
    let j = nameStart;
    while (j < length && NAME_CHAR.test(html[j]!)) j++;
    const tag = html.slice(nameStart, j).toLowerCase();
    // As in HTML parsing, a self-closing flag on a non-void element is ignored.
    const { attrs, end } = readAttributes(html, j);
    i = textStart = end;
    if (isEnd) {
      renderer.endTag(tag);
      continue;
    }
    renderer.startTag(tag, attrs);
    if (RAW_TEXT.has(tag)) {
      const close = findClosingTag(html, tag, i);
      const content = html.slice(i, close < 0 ? length : close);
      renderer.data(tag === "title" || tag === "textarea" ? decodeHtmlEntities(content) : content);
      i = textStart = close < 0 ? length : close;
    }
  }
  flushText(length);
  return { text: renderer.finish(), hidden: renderer.hiddenText, truncated: renderer.truncated };
}

function findClosingTag(html: string, tag: string, from: number): number {
  const lower = `</${tag}`;
  let at = from;
  for (;;) {
    const found = html.indexOf("</", at);
    if (found < 0) return -1;
    if (html.slice(found, found + lower.length).toLowerCase() === lower && !NAME_CHAR.test(html[found + lower.length] ?? ">")) {
      return found;
    }
    at = found + 2;
  }
}

/** Read attributes from position `i` (just after the tag name) to the closing `>`. */
function readAttributes(html: string, i: number): { attrs: Attributes; end: number } {
  const attrs: Attributes = [];
  const length = html.length;
  while (i < length) {
    const ch = html[i]!;
    if (ch === ">") return { attrs, end: i + 1 };
    if (ch === "/" || /\s/.test(ch)) {
      i++;
      continue;
    }
    let j = i;
    while (j < length && !/[\s/>=]/.test(html[j]!)) j++;
    const name = html.slice(i, Math.max(j, i + 1)).toLowerCase();
    i = Math.max(j, i + 1);
    while (i < length && /\s/.test(html[i]!)) i++;
    let value = "";
    if (html[i] === "=") {
      i++;
      while (i < length && /\s/.test(html[i]!)) i++;
      const quote = html[i];
      if (quote === '"' || quote === "'") {
        const close = html.indexOf(quote, i + 1);
        value = html.slice(i + 1, close < 0 ? length : close);
        i = close < 0 ? length : close + 1;
      } else {
        let k = i;
        while (k < length && !/[\s>]/.test(html[k]!)) k++;
        value = html.slice(i, k);
        i = k;
      }
    }
    if (attrs.length < 256) attrs.push([name, decodeHtmlEntities(value)]);
  }
  return { attrs, end: length };
}

const ENTITIES: Record<string, string> = {
  amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", ensp: " ", emsp: " ", thinsp: " ",
  zwnj: "‌", zwj: "‍", shy: "­", copy: "©", reg: "®", trade: "™", hellip: "…", mdash: "—",
  ndash: "–", lsquo: "‘", rsquo: "’", sbquo: "‚", ldquo: "“", rdquo: "”", bdquo: "„", bull: "•", middot: "·",
  euro: "€", pound: "£", yen: "¥", cent: "¢", sect: "§", para: "¶", deg: "°", plusmn: "±", times: "×",
  divide: "÷", laquo: "«", raquo: "»", lsaquo: "‹", rsaquo: "›", iexcl: "¡", iquest: "¿", dagger: "†",
  Dagger: "‡", permil: "‰", prime: "′", Prime: "″", frac12: "½", frac14: "¼", frac34: "¾", micro: "µ",
  larr: "←", rarr: "→", uarr: "↑", darr: "↓", harr: "↔", check: "✓", hearts: "♥", star: "☆",
};

export function decodeHtmlEntities(text: string): string {
  if (!text.includes("&")) return text;
  return text.replace(/&(#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});?/g, (match, body: string) => {
    if (body[0] === "#") {
      const code = body[1] === "x" || body[1] === "X" ? Number.parseInt(body.slice(2), 16) : Number(body.slice(1));
      if (!Number.isFinite(code) || code === 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) return "�";
      return String.fromCodePoint(code);
    }
    return ENTITIES[body] ?? ENTITIES[body.toLowerCase()] ?? match;
  });
}
