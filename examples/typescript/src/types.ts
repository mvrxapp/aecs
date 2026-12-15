export interface Address {
  name: string | null;
  email: string;
}

export interface NormalizedEmail {
  messageId: string;
  threadId: string;
  metadata: {
    /** The first mailbox in From, or null when From names no mailbox. */
    from: Address | null;
    sender?: Address | null;
    replyTo?: Address[];
    to: Address[];
    cc: Address[];
    bcc: Address[];
    subject: string | null;
    date: string | null;
    timestamp: number | null;
    /** Supplied by the transport through ParseOptions.receivedAt; never derived from Date (AECS-1 §6.2). */
    receivedAt?: string | null;
    autoSubmitted?: string | null;
    listId?: string | null;
  };
  content: {
    /** Original message octets: UTF-8 text, or base64 when rawFullEncoding is "base64" (AECS-1 §4.3). */
    rawFull: string | null;
    rawFullEncoding?: "utf8" | "base64" | null;
    /** Deprecated in AECS-1 1.2. */
    raw: string | null;
    html: string | null;
    text: string | null;
    clean: string | null;
    forAI: string | null;
    /** clean as typed segments (AECS-1 §4.3.5); absent when clean fell back to text. */
    segments?: Segment[] | null;
  };
  thread: {
    position: number | null;
    inReplyTo: string | null;
    references: string[];
    threadIdSource?: ThreadIdSource;
  };
  attachments: Attachment[];
  signals?: {
    isReply?: boolean | null;
    isForward?: boolean | null;
    hasListUnsubscribe?: boolean | null;
  };
  security?: {
    /** SHA-256 over exactly the octets rawFull holds, computed by this producer. */
    sourceDigest?: { alg: string; value: string } | null;
  };
  processing: {
    processedAt: string;
    specVersion: string;
    /** "text/html" when any selected body leaf was HTML (AECS-1 §4.3.2). */
    textSource?: "text/plain" | "text/html" | null;
    /** True when cleanup would have emptied a non-empty body, so clean fell back to text (AECS-1 §4.3.1). */
    cleanFallback?: boolean;
    /** True when forAI was cut; a sender can type "[truncated]", so rely on this flag (AECS-1 §4.3.4). */
    forAITruncated?: boolean;
    producer?: { name: string; version: string };
    /** Registered warning codes (AECS-1 §4.7). */
    warnings?: string[];
    /** Attachment handler failures. Not an AECS-1 field, so it carries the x_ prefix (AECS-1 §9). */
    x_attachmentErrors?: AttachmentError[];
  };
}

export type SegmentKind = "authored" | "quoted-context" | "forwarded" | "omission-marker";

export interface Segment {
  id: string;
  kind: SegmentKind;
  text: string;
}

export type ThreadIdSource = "references" | "in-reply-to" | "message-id" | "fallback";

export interface ParsedEmail extends NormalizedEmail {
  forAI(options?: ForAIOptions): string;
}

export interface Attachment {
  id: string;
  filename: string;
  contentType: string;
  size: number;
  cid: string | null;
  content(): Promise<Uint8Array>;
  extractedText?: string | null;
  blobKey?: string | null;
}

export interface AttachmentError {
  filename: string;
  message: string;
}

export interface ParseOptions extends ForAIOptions {
  maxBodyBytes?: number;
  /**
   * When the system of record received the message (IMAP INTERNALDATE, a webhook's receipt
   * time): an ISO 8601 instant, a Date or epoch seconds. Stored as metadata.receivedAt.
   */
  receivedAt?: string | number | Date | null;
  /** processing.producer. Default: this package's name and version. Null leaves it out. */
  producer?: { name: string; version: string } | null;
  cleaner?: (text: string) => string | Promise<string>;
  onAttachment?: AttachmentHandler;
  threadIdResolver?: (headers: RawHeaders) => string | Promise<string>;
  specVersion?: string;
  /**
   * Append aggregated attachment text (via extractedText) when rendering with email.forAI().
   * The stored content.forAI never includes it (AECS-1 §4.3.4). Default: false.
   */
  attachmentsInForAI?: boolean;
  /** Options forwarded to buildAttachmentContext when attachmentsInForAI is true. */
  attachmentsForAIOptions?: AttachmentsForAIOptions;
}

export interface AttachmentsForAIOptions {
  /** Max characters per attachment. Default: 4_000. */
  maxCharsPerAttachment?: number;

  /** Max total characters across all attachments. Default: 16_000. */
  maxTotalChars?: number;

  /**
   * Wrap each attachment's text block. Default: wrappers.xml("attachment").
   * Set to null to disable wrapping.
   */
  wrapper?: ForAIWrapper | null;

  /**
   * Which content types to include. Accepts exact types or glob patterns.
   * Default: include all attachments that have extractedText set.
   * Example: ["application/pdf", "image/*", "audio/*"]
   */
  include?: string[];

  /**
   * Label format for each attachment block.
   * Default: (att) => att.filename
   */
  label?: (att: Attachment) => string;
}

export interface ForAIOptions {
  /** Limit in Unicode code points. Default: 8_000. */
  forAIMaxChars?: number;
  /** Applied only when rendering with email.forAI() or EmailThread.forAI(); never stored. */
  wrapper?: ForAIWrapper | null;
}

export interface ForAIWrapper {
  wrap(content: string, email: NormalizedEmail): string;
}

export type AttachmentHandler = (
  attachment: Attachment,
  ctx: { messageId: string },
) => Promise<void> | void;

export interface RawHeaders {
  messageId: string | null;
  inReplyTo: string | null;
  references: string[];
  from: string | null;
  subject: string | null;
  date: string | null;
}

export interface ThreadForAIOptions extends ForAIOptions {
  maxMessages?: number;
  maxCharsPerMessage?: number;
  includeMetadata?: boolean;
  order?: "asc" | "desc";
}
