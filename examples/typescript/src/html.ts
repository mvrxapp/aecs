/**
 * Text rendering of an HTML body (AECS-1 §4.3.3).
 *
 * The document is parsed with parse5, a WHATWG HTML parser, with scripting disabled, so every
 * piece of text belongs to the element a browser would put it in: raw text elements, implied
 * end tags, table scope boundaries, foster parenting and the adoption agency algorithm are the
 * parser's, not a hand-written approximation. The tree is then walked once, iteratively.
 *
 * Three rules of AECS-1 narrow what the parser decides:
 * - The first start tag token named frameset, select, svg, math, template or noscript (a cut
 *   tag) ends the readable content: parsing stops just before it, and the tag and everything
 *   after it are hidden content, so `hidden` is set.
 * - The document mode comes from the DOCTYPE only when it has the plain form of DOCTYPE_FORM
 *   below; any other DOCTYPE, or none, is quirks mode.
 * - U+0000 is what the parser makes of it: dropped from text, U+FFFD in raw text, attributes and
 *   names. A U+FFFD never counts as hidden text.
 *
 * Content of head, title, style and script and comments is left out without a warning. Hidden
 * content is left out too: elements with the hidden attribute or an inline style of
 * display:none or visibility:hidden (and, as the specification recommends, font-size:0 and
 * opacity:0), the content of datalist, iframe, noembed, noframes, rp, audio, canvas, object
 * and video, a dialog without open and a details without open apart from its first summary
 * child. `hidden` reports that hidden text other than White_Space and U+FFFD was dropped, or
 * that a cut tag ended the content, so the caller can add `hidden-content`.
 *
 * Bounds: the parser's work per tag grows with the depth of open elements and with the
 * attributes of the tag, so parsing stops when more than MAX_HTML_DEPTH elements are open or a
 * tag has more than MAX_HTML_ATTRIBUTES attributes. What was parsed before that point is
 * rendered and `truncated` is set, so the caller can add `body-truncated`. parse5's default
 * tree adapter is quadratic in three places, which the adapter here replaces: merging the
 * attributes of a repeated html or body start tag, and inserting a foster-parented node or
 * text before a table. With those and the bounds, the time grows linearly with the input
 * (the unit tests time each adversarial shape at about 1 MB).
 */
import {
  type DefaultTreeAdapterMap,
  type DefaultTreeAdapterTypes,
  html as HTML,
  Parser,
  type TreeAdapter,
  Token,
  defaultTreeAdapter,
} from "parse5";

type P5Node = DefaultTreeAdapterTypes.Node;
type P5Element = DefaultTreeAdapterTypes.Element;
type P5Document = DefaultTreeAdapterTypes.Document;

/** Most elements open at once. Past it, parsing stops and the rest is left out (a body limit). */
export const MAX_HTML_DEPTH = 512;

/**
 * Deepest `<blockquote>` nesting written as `> ` prefixes (AECS-1 §4.3.3). Deeper quotes keep
 * this prefix, so a run of nested blockquotes cannot make the text grow quadratically.
 */
export const MAX_QUOTE_DEPTH = 32;
/** Most attributes on one tag. Past it, parsing stops and the rest is left out (a body limit). */
export const MAX_HTML_ATTRIBUTES = 256;

/** Content that is never text: left out with no warning. */
const EXCLUDED = new Set(["head", "title", "style", "script"]);
/** The first start tag with one of these names ends the readable content (AECS-1 §4.3.3). */
const CUT_TAGS = new Set(["frameset", "select", "svg", "math", "template", "noscript"]);
/** Elements whose content a browser never renders: their text is hidden content. */
const UNRENDERED = new Set(["datalist", "noembed", "noframes", "rp", "iframe", "object", "canvas", "video", "audio"]);
const BLOCK = new Set([
  "address", "article", "aside", "blockquote", "caption", "center", "dd", "details", "dialog", "div", "dl", "dt",
  "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
  "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
]);
const PARAGRAPH = new Set(["p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre"]);
/** A character that makes dropped text hidden content: not White_Space and not U+FFFD. */
const NOT_WHITE_SPACE = /[^\p{White_Space}\uFFFD]/u;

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
    this.lines.push(this.quoteDepth ? "> ".repeat(Math.min(this.quoteDepth, MAX_QUOTE_DEPTH)) + line : line);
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

/** Thrown from the parser's hooks at the first cut tag. */
class HtmlCut extends Error {}

// The WHATWG "initial" insertion mode's quirks conditions for a DOCTYPE, lowercased; the
// identifiers are compared ASCII case-insensitively. Limited-quirks mode builds the same tree
// as no-quirks mode.
const QUIRKS_PUBLIC_IDS = new Set(["-//w3o//dtd w3 html strict 3.0//en//", "-/w3c/dtd html 4.0 transitional/en", "html"]);
const QUIRKS_SYSTEM_ID = "http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd";
const QUIRKS_PUBLIC_PREFIXES = [
  "+//silmaril//dtd html pro v0r11 19970101//", "-//as//dtd html 3.0 aswedit + extensions//",
  "-//advasoft ltd//dtd html 3.0 aswedit + extensions//", "-//ietf//dtd html 2.0 level 1//",
  "-//ietf//dtd html 2.0 level 2//", "-//ietf//dtd html 2.0 strict level 1//",
  "-//ietf//dtd html 2.0 strict level 2//", "-//ietf//dtd html 2.0 strict//", "-//ietf//dtd html 2.0//",
  "-//ietf//dtd html 2.1e//", "-//ietf//dtd html 3.0//", "-//ietf//dtd html 3.2 final//", "-//ietf//dtd html 3.2//",
  "-//ietf//dtd html 3//", "-//ietf//dtd html level 0//", "-//ietf//dtd html level 1//",
  "-//ietf//dtd html level 2//", "-//ietf//dtd html level 3//", "-//ietf//dtd html strict level 0//",
  "-//ietf//dtd html strict level 1//", "-//ietf//dtd html strict level 2//", "-//ietf//dtd html strict level 3//",
  "-//ietf//dtd html strict//", "-//ietf//dtd html//", "-//metrius//dtd metrius presentational//",
  "-//microsoft//dtd internet explorer 2.0 html strict//", "-//microsoft//dtd internet explorer 2.0 html//",
  "-//microsoft//dtd internet explorer 2.0 tables//", "-//microsoft//dtd internet explorer 3.0 html strict//",
  "-//microsoft//dtd internet explorer 3.0 html//", "-//microsoft//dtd internet explorer 3.0 tables//",
  "-//netscape comm. corp.//dtd html//", "-//netscape comm. corp.//dtd strict html//",
  "-//o'reilly and associates//dtd html 2.0//", "-//o'reilly and associates//dtd html extended 1.0//",
  "-//o'reilly and associates//dtd html extended relaxed 1.0//", "-//sq//dtd html 2.0 hotmetal + extensions//",
  "-//softquad software//dtd hotmetal pro 6.0::19990601::extensions to html 4.0//",
  "-//softquad//dtd hotmetal pro 4.0::19971010::extensions to html 4.0//", "-//spyglass//dtd html 2.0 extended//",
  "-//sun microsystems corp.//dtd hotjava html//", "-//sun microsystems corp.//dtd hotjava strict html//",
  "-//w3c//dtd html 3 1995-03-24//", "-//w3c//dtd html 3.2 draft//", "-//w3c//dtd html 3.2 final//",
  "-//w3c//dtd html 3.2//", "-//w3c//dtd html 3.2s draft//", "-//w3c//dtd html 4.0 frameset//",
  "-//w3c//dtd html 4.0 transitional//", "-//w3c//dtd html experimental 19960712//",
  "-//w3c//dtd html experimental 970421//", "-//w3c//dtd w3 html//", "-//w3o//dtd w3 html 3.0//",
  "-//webtechs//dtd mozilla html 2.0//", "-//webtechs//dtd mozilla html//",
];
const QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM = ["-//w3c//dtd html 4.01 frameset//", "-//w3c//dtd html 4.01 transitional//"];

/**
 * The only DOCTYPE form whose name and identifiers are read (AECS-1 §4.3.3): `<!DOCTYPE`, ASCII
 * whitespace and a name, then optionally `PUBLIC` and a quoted public identifier with an
 * optional quoted system identifier, or `SYSTEM` and a quoted system identifier, then optional
 * ASCII whitespace and `>`. Keywords are ASCII case-insensitive (the `i` flag without `u` folds
 * no other character onto an ASCII letter); an identifier is in double or single quotes and
 * holds no U+0000. Anchored and unambiguous: linear.
 */
const QUOTED = `("[^"\\0]*"|'[^'\\0]*')`;
const DOCTYPE_FORM = new RegExp(
  `^<!doctype[\\t\\n\\f ]+([^\\t\\n\\f >\\0]+)` +
    `(?:[\\t\\n\\f ]+(?:public[\\t\\n\\f ]+${QUOTED}(?:[\\t\\n\\f ]+${QUOTED})?|system[\\t\\n\\f ]+${QUOTED}))?` +
    `[\\t\\n\\f ]*>$`,
  "i",
);

/** True when a DOCTYPE (its markup from `<!` to `>`, line breaks as LF) gives quirks mode. */
export function doctypeIsQuirks(raw: string): boolean {
  const match = DOCTYPE_FORM.exec(raw);
  if (!match) return true;
  const [, name, publicQuoted, systemAfterPublic, systemOnly] = match;
  if (asciiLower(name!) !== "html") return true;
  const publicId = publicQuoted === undefined ? null : asciiLower(publicQuoted.slice(1, -1));
  const systemQuoted = systemAfterPublic ?? systemOnly;
  const systemId = systemQuoted === undefined ? null : asciiLower(systemQuoted.slice(1, -1));
  if (systemId === QUIRKS_SYSTEM_ID) return true;
  if (publicId !== null) {
    if (QUIRKS_PUBLIC_IDS.has(publicId) || QUIRKS_PUBLIC_PREFIXES.some((prefix) => publicId.startsWith(prefix))) {
      return true;
    }
    if (systemId === null && QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM.some((prefix) => publicId.startsWith(prefix))) {
      return true;
    }
  }
  return false;
}

/**
 * Parse a document up to the first cut tag; past a bound, the tree built so far and
 * `truncated`. `cut` is true when a cut tag ended the content.
 */
function parseDocument(html: string): { document: P5Document; truncated: boolean; cut: boolean } {
  let open = 0;
  // The markup of the DOCTYPE the parser is processing, while it processes it.
  let doctype: string | null = null;
  // The attribute names of each element that has adopted attributes from a repeated html or
  // body start tag, so each adoption costs the size of the tag, not of the element.
  const attributeNames = new WeakMap<P5Element, Set<string>>();
  const treeAdapter: TreeAdapter<DefaultTreeAdapterMap> = {
    ...defaultTreeAdapter,
    // The default adapter builds a set of the recipient's attribute names on every call.
    adoptAttributes(recipient, attrs) {
      let names = attributeNames.get(recipient);
      if (names === undefined) {
        names = new Set(recipient.attrs.map((attr) => attr.name));
        attributeNames.set(recipient, names);
      }
      for (const attr of attrs) {
        if (names.has(attr.name)) continue;
        names.add(attr.name);
        recipient.attrs.push(attr);
      }
    },
    // The default adapter finds the reference node by searching from the first child. A
    // foster-parented node goes just before the table, which is the last or a late child, so
    // the search runs from the end.
    insertBefore(parentNode, newNode, referenceNode) {
      parentNode.childNodes.splice(parentNode.childNodes.lastIndexOf(referenceNode), 0, newNode);
      newNode.parentNode = parentNode;
    },
    insertTextBefore(parentNode, text, referenceNode) {
      const index = parentNode.childNodes.lastIndexOf(referenceNode);
      const previous = parentNode.childNodes[index - 1];
      if (previous !== undefined && defaultTreeAdapter.isTextNode(previous)) {
        previous.value += text;
        return;
      }
      const node = defaultTreeAdapter.createTextNode(text);
      parentNode.childNodes.splice(index, 0, node);
      node.parentNode = parentNode;
    },
    // The parser sets the mode once, in the initial insertion mode: from the DOCTYPE token
    // there, otherwise quirks. The mode is taken from the DOCTYPE's markup instead.
    setDocumentMode(document, mode) {
      document.mode =
        doctype === null ? mode : doctypeIsQuirks(doctype) ? HTML.DOCUMENT_MODE.QUIRKS : HTML.DOCUMENT_MODE.NO_QUIRKS;
    },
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
  // parse5 is pinned to an exact version; the hooks below wrap its tokenizer and its token
  // handlers. The tokenizer reads the whole input as one chunk, so its offset indexes `html`.
  const tokenizer = parser.tokenizer as unknown as {
    _leaveAttrName(): void;
    _stateMarkupDeclarationOpen(cp: number): void;
    currentToken: { attrs: unknown[] } | null;
    preprocessor: { offset: number };
  };
  // parse5 checks each new attribute against the tag's earlier ones, so one tag costs the
  // square of its attribute count.
  const leaveAttrName = tokenizer._leaveAttrName;
  tokenizer._leaveAttrName = function (this: typeof tokenizer) {
    if ((this.currentToken?.attrs.length ?? 0) >= MAX_HTML_ATTRIBUTES) throw new HtmlLimit();
    leaveAttrName.call(this);
  };
  // "<!" has been read when this state starts, with the offset at the character after it.
  let declarationStart = 0;
  const markupDeclarationOpen = tokenizer._stateMarkupDeclarationOpen;
  tokenizer._stateMarkupDeclarationOpen = function (this: typeof tokenizer, cp: number) {
    declarationStart = this.preprocessor.offset - 2;
    markupDeclarationOpen.call(this, cp);
  };
  // A DOCTYPE token is emitted at its ">" (or at the end of the input).
  const onDoctype = parser.onDoctype;
  parser.onDoctype = function (this: typeof parser, token: Token.DoctypeToken) {
    doctype = html.slice(declarationStart, tokenizer.preprocessor.offset + 1).replace(/\r\n?/g, "\n");
    try {
      onDoctype.call(this, token);
    } finally {
      doctype = null;
    }
  };
  // Two places where parse5 7.3.0 departs from the HTML Standard and would show hidden text.
  // `search` is a special element, so end tags and list items do not close across it.
  const internals = parser as unknown as {
    _isSpecialElement(element: DefaultTreeAdapterTypes.Element, id: HTML.TAG_ID): boolean;
    insertionMode: number;
    originalInsertionMode: number;
  };
  const isSpecialElement = internals._isSpecialElement;
  internals._isSpecialElement = function (this: typeof parser, element, id) {
    if (id === HTML.TAG_ID.SEARCH && element.namespaceURI === HTML.NS.HTML) return true;
    return isSpecialElement.call(this, element, id);
  };
  // In a row, `</tbody>`, `</tfoot>` and `</thead>` are ignored when no element of that name is
  // in table scope. parse5 also closes the row when the tr is in scope; passing the token on as
  // `</col>`, which "in row" ignores, keeps the Standard's result and still flushes pending
  // table text. These are parse5's InsertionMode values for "in table text" and "in row".
  const IN_TABLE_TEXT = 9;
  const IN_ROW = 13;
  const onEndTag = parser.onEndTag;
  parser.onEndTag = function (this: typeof parser, token: Token.TagToken) {
    const mode = internals.insertionMode === IN_TABLE_TEXT ? internals.originalInsertionMode : internals.insertionMode;
    const section = token.tagID === HTML.TAG_ID.TBODY || token.tagID === HTML.TAG_ID.TFOOT || token.tagID === HTML.TAG_ID.THEAD;
    if (mode === IN_ROW && section && !this.openElements.hasInTableScope(token.tagID)) {
      token = { ...token, tagName: "col", tagID: HTML.TAG_ID.COL };
    }
    onEndTag.call(this, token);
  };
  const onStartTag = parser.onStartTag;
  parser.onStartTag = function (this: typeof parser, token: Token.TagToken) {
    if (CUT_TAGS.has(token.tagName)) {
      // §4.3.3: the leaf is parsed as if its octets ended here, so text the parser still holds
      // (pending table text) is emitted as at the end of input before the cut.
      this.onEof({ type: Token.TokenType.EOF, location: null });
      throw new HtmlCut();
    }
    onStartTag.call(this, token);
  };
  try {
    parser.tokenizer.write(html, true);
  } catch (error) {
    if (error instanceof HtmlCut) return { document: parser.document, truncated: false, cut: true };
    if (!(error instanceof HtmlLimit)) throw error;
    return { document: parser.document, truncated: true, cut: false };
  }
  return { document: parser.document, truncated: false, cut: false };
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
  const { document, truncated, cut } = parseDocument(html);
  const renderer = new Renderer();
  renderer.hiddenText = cut;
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
