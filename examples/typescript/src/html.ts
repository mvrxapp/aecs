/**
 * Text rendering of an HTML body (AECS-1 §4.3.3).
 *
 * The document is parsed with parse5, a WHATWG HTML parser, with scripting disabled, so every
 * piece of text belongs to the element a browser would put it in: raw text elements, implied
 * end tags, table scope boundaries, foster parenting and the adoption agency algorithm are the
 * parser's, not a hand-written approximation. The tree is then walked once, iteratively.
 *
 * Content of head, title, style, script and template and comments is left out without a
 * warning. Hidden content is left out too: elements with the hidden attribute or an inline
 * style of display:none or visibility:hidden (and, as the specification recommends,
 * font-size:0 and opacity:0), the content of datalist, iframe, noembed, noframes, rp, audio,
 * canvas, object and video, a dialog without open and a details without open apart from its
 * first summary child. `hidden` reports that hidden text other than White_Space was dropped,
 * so the caller can add `hidden-content`.
 *
 * Bounds: the parser's work per tag grows with the depth of open elements and with the
 * attributes of the tag, so parsing stops when more than MAX_HTML_DEPTH elements are open or a
 * tag has more than MAX_HTML_ATTRIBUTES attributes. What was parsed before that point is
 * rendered and `truncated` is set, so the caller can add `body-truncated`. Work is linear in
 * the input times those bounds.
 */
import { type DefaultTreeAdapterMap, type DefaultTreeAdapterTypes, Parser, type TreeAdapter, defaultTreeAdapter } from "parse5";

type P5Node = DefaultTreeAdapterTypes.Node;
type P5Element = DefaultTreeAdapterTypes.Element;
type P5Document = DefaultTreeAdapterTypes.Document;

/** Most elements open at once. Past it, parsing stops and the rest is left out (a body limit). */
export const MAX_HTML_DEPTH = 512;
/** Most attributes on one tag. Past it, parsing stops and the rest is left out (a body limit). */
export const MAX_HTML_ATTRIBUTES = 256;

/** Content that is never text: left out with no warning. */
const EXCLUDED = new Set(["head", "title", "style", "script", "template"]);
/** Elements whose content a browser never renders: their text is hidden content. */
const UNRENDERED = new Set(["datalist", "noembed", "noframes", "rp", "iframe", "object", "canvas", "video", "audio"]);
const BLOCK = new Set([
  "address", "article", "aside", "blockquote", "caption", "center", "dd", "details", "dialog", "div", "dl", "dt",
  "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
  "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
]);
const PARAGRAPH = new Set(["p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre"]);
const NOT_WHITE_SPACE = /[^\p{White_Space}]/u;

class Renderer {
  hiddenText = false;
  private lines: string[] = [];
  private current: string[] = [];
  private quoteDepth = 0;
  private pre = 0;
  private anchors: Array<[string, string[]]> = [];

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

  start(tag: string, element: P5Element): void {
    if (tag === "br") return this.flushBreak();
    if (tag === "hr") return this.flush(true);
    if (tag === "blockquote") {
      this.flush(true);
      this.quoteDepth += 1;
    } else if (BLOCK.has(tag)) this.flush(PARAGRAPH.has(tag));
    if (tag === "pre") this.pre += 1;
    if (tag === "a") this.anchors.push([trimAscii(attribute(element, "href") ?? ""), []]);
  }

  end(tag: string): void {
    if (tag === "a" && this.anchors.length) {
      const [href, parts] = this.anchors.pop()!;
      const visible = parts.join("").replace(/[ \t\n\r\f\v]+/g, " ").trim();
      if (visible && /^https?:\/\//i.test(href) && trimTrailingSlashes(visible) !== trimTrailingSlashes(href)) {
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

  data(text: string): void {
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

/** The value of an element's attribute (the first of that name, as the parser keeps it), or null. */
function attribute(element: P5Element, name: string): string | null {
  for (const attr of element.attrs) if (attr.name === name) return attr.value;
  return null;
}

/** Thrown from the parser's hooks when a bound is reached. */
class HtmlLimit extends Error {}

/** Parse a document; past a bound, the tree built so far and `truncated`. */
function parseDocument(html: string): { document: P5Document; truncated: boolean } {
  let open = 0;
  const treeAdapter: TreeAdapter<DefaultTreeAdapterMap> = {
    ...defaultTreeAdapter,
    // Every push onto and every removal from the stack of open elements calls one of these.
    onItemPush() {
      open += 1;
      if (open > MAX_HTML_DEPTH) throw new HtmlLimit();
    },
    onItemPop() {
      open -= 1;
    },
  };
  const parser = new Parser<DefaultTreeAdapterMap>({ treeAdapter, scriptingEnabled: false });
  // parse5 checks each new attribute against the tag's earlier ones, so one tag costs the
  // square of its attribute count. parse5 is pinned to an exact version; this wraps the
  // tokenizer step that adds an attribute to the tag.
  const tokenizer = parser.tokenizer as unknown as {
    _leaveAttrName(): void;
    currentToken: { attrs: unknown[] } | null;
  };
  const leaveAttrName = tokenizer._leaveAttrName;
  tokenizer._leaveAttrName = function (this: typeof tokenizer) {
    if ((this.currentToken?.attrs.length ?? 0) >= MAX_HTML_ATTRIBUTES) throw new HtmlLimit();
    leaveAttrName.call(this);
  };
  try {
    parser.tokenizer.write(html, true);
  } catch (error) {
    if (!(error instanceof HtmlLimit)) throw error;
    return { document: parser.document, truncated: true };
  }
  return { document: parser.document, truncated: false };
}

interface Frame {
  node: P5Node;
  /** Text inside is left out without a warning. */
  excluded: boolean;
  /** Text inside is hidden content. */
  hidden: boolean;
  /** Set for the exit visit of a rendered element: its tag. */
  exit?: string;
}

/**
 * Render HTML as text. Returns the text, whether hidden content was dropped and whether
 * parsing stopped at a bound. Never throws for string input.
 */
export function renderHtml(html: string): { text: string; hidden: boolean; truncated: boolean } {
  const { document, truncated } = parseDocument(html);
  const renderer = new Renderer();
  const pending: Frame[] = [{ node: document, excluded: false, hidden: false }];
  while (pending.length) {
    const frame = pending.pop()!;
    const { node } = frame;
    if (frame.exit !== undefined) {
      renderer.end(frame.exit);
      continue;
    }
    if (node.nodeName === "#text") {
      if (frame.excluded) continue;
      const text = (node as DefaultTreeAdapterTypes.TextNode).value;
      if (!frame.hidden) renderer.data(text);
      else if (NOT_WHITE_SPACE.test(text)) renderer.hiddenText = true;
      continue;
    }
    if (!("childNodes" in node)) continue; // a comment or a doctype
    const excluded = frame.excluded || ("tagName" in node && EXCLUDED.has(node.tagName));
    let hidden = frame.hidden;
    let firstSummary: P5Node | null | undefined;
    if ("tagName" in node) {
      const tag = node.tagName;
      if (
        attribute(node, "hidden") !== null ||
        hiddenByStyle(attribute(node, "style") ?? "") ||
        UNRENDERED.has(tag) ||
        (tag === "dialog" && attribute(node, "open") === null)
      ) {
        hidden = true;
      }
      if (tag === "details" && attribute(node, "open") === null) {
        // Everything but the first summary child is hidden.
        firstSummary = node.childNodes.find((child) => "tagName" in child && child.tagName === "summary") ?? null;
      }
      if (!excluded && !hidden) {
        renderer.start(tag, node);
        pending.push({ node, excluded, hidden, exit: tag });
      }
      if (tag === "template") continue; // its content is a separate fragment, and excluded
    }
    for (let i = node.childNodes.length - 1; i >= 0; i--) {
      const child = node.childNodes[i]!;
      pending.push({ node: child, excluded, hidden: hidden || (firstSummary !== undefined && child !== firstSummary) });
    }
  }
  return { text: renderer.finish(), hidden: renderer.hiddenText, truncated };
}

/**
 * True when an inline style (character references already decoded) hides its element
 * (AECS-1 §4.3.3). CSS comments are removed first (`/*` to the next `*\/`, or to the end); the
 * rest is split into declarations on `;`, each at its first `:`; CSS escapes are decoded in the
 * name and the value; both are trimmed of ASCII whitespace; a trailing `!important` (optional
 * ASCII whitespace after `!`, any ASCII case) is removed from the value, which is trimmed
 * again; names and values are compared ASCII case-insensitively. Scans only: linear.
 */
export function hiddenByStyle(style: string): boolean {
  for (const declaration of stripCssComments(style).split(";")) {
    const colon = declaration.indexOf(":");
    if (colon < 0) continue;
    const name = asciiLower(trimAscii(decodeCssEscapes(declaration.slice(0, colon))));
    const value = asciiLower(trimAscii(withoutImportant(trimAscii(decodeCssEscapes(declaration.slice(colon + 1))))));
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
const HEX_DIGIT = /^[0-9A-Fa-f]$/;

/** `value` without a trailing `!important`: "!", optional ASCII whitespace, "important" in any ASCII case. */
function withoutImportant(value: string): string {
  const word = "important";
  if (value.length < word.length + 1 || asciiLower(value.slice(-word.length)) !== word) return value;
  let bang = value.length - word.length;
  while (bang > 0 && isAsciiWhitespace(value[bang - 1])) bang--;
  return bang > 0 && value[bang - 1] === "!" ? value.slice(0, bang - 1) : value;
}

/**
 * Decode CSS escapes: `\` and one to six hex digits is that code point (U+FFFD for zero, a
 * surrogate or above U+10FFFF), and one whitespace character after the digits is consumed
 * (CR LF counts as one); `\` and any other character is that character. A `\` before a line
 * break (LF, CR or FF) or at the end is kept as written.
 */
export function decodeCssEscapes(value: string): string {
  if (!value.includes("\\")) return value;
  let out = "";
  let i = 0;
  const n = value.length;
  while (i < n) {
    const ch = value[i]!;
    const next = value[i + 1];
    if (ch !== "\\" || next === undefined || next === "\n" || next === "\r" || next === "\f") {
      out += ch;
      i += 1;
      continue;
    }
    let j = i + 1;
    while (j < n && j - i - 1 < 6 && HEX_DIGIT.test(value[j]!)) j++;
    if (j === i + 1) {
      out += next;
      i += 2;
      continue;
    }
    const code = Number.parseInt(value.slice(i + 1, j), 16);
    out += code === 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff) ? "�" : String.fromCodePoint(code);
    if (value.startsWith("\r\n", j)) j += 2;
    else if (j < n && (value[j] === " " || isAsciiWhitespace(value[j]))) j += 1;
    i = j;
  }
  return out;
}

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

/** ASCII-lowercase: other characters are left as they are. */
function asciiLower(value: string): string {
  return value.replace(/[A-Z]+/g, (upper) => upper.toLowerCase());
}

function isAsciiWhitespace(ch: string | undefined): boolean {
  return ch === " " || ch === "\t" || ch === "\n" || ch === "\f" || ch === "\r";
}

/** Trim ASCII whitespace (tab, LF, FF, CR, space) from both ends. */
function trimAscii(value: string): string {
  let from = 0;
  let to = value.length;
  while (from < to && isAsciiWhitespace(value[from])) from++;
  while (to > from && isAsciiWhitespace(value[to - 1])) to--;
  return value.slice(from, to);
}

/** `value` without trailing slashes. A scan: `/\/+$/` is quadratic on many slash runs. */
function trimTrailingSlashes(value: string): string {
  let end = value.length;
  while (end > 0 && value[end - 1] === "/") end--;
  return value.slice(0, end);
}
