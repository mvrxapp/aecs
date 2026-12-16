---
title: "12. Configuration Reference"
---


### 12.1 `ParseOptions`

| Option | Type | Default | Description |
|---|---|---|---|
| `maxBodyBytes` | `number` | 10 MiB | Max bytes read from the message |
| `forAIMaxChars` | `number` | `8_000` | Max code points in `content.forAI` |
| `cleaner` | `fn` | built-in | Custom quote/signature stripper. Receives the full `text`, quotes included |
| `wrapper` | `ForAIWrapper` | none | Delimiter wrapper applied by `email.forAI()`; never stored in `content.forAI` |
| `onAttachment` | `fn` | none | Callback per attachment during parse |
| `attachmentsInForAI` | `boolean` | `false` | Append `att.extractedText` when rendering with `email.forAI()`; never stored in `content.forAI`. Something must set `extractedText` first, such as your `onAttachment` handler (the built-in processors in [§9.3](/aecs-1/guides/typescript-sdk/09-attachment-handling/#93-built-in-cf-processor--store-to-r2)–[9.8](/aecs-1/guides/typescript-sdk/09-attachment-handling/#98-async-extraction-large-files-via-queue) are roadmap) |
| `attachmentsForAIOptions` | `AttachmentsForAIOptions` | defaults | Per-attachment and total limits, wrapping and content-type filter for `attachmentsInForAI` |
| `threadIdResolver` | `fn` | AECS-1 [§5](/aecs-1/specs/aecs-1/07-threading/) | Custom `threadId` calculation |
| `specVersion` | `string` | `"1.2"` | Stamp in `processing.specVersion` |

### 12.2 `ThreadForAIOptions`

| Option | Type | Default | Description |
|---|---|---|---|
| `maxMessages` | `number` | all | Limit to N most recent messages |
| `maxCharsPerMessage` | `number` | `2_000` | Truncate each message |
| `wrapper` | `ForAIWrapper` | none | Per-message wrapper |
| `includeMetadata` | `boolean` | `true` | Prepend sender + date per message |
| `order` | `"asc" \| "desc"` | `"asc"` | Chronological or reverse |

### 12.3 `ComposeOptions`

> **Status: Roadmap.** This section specifies a planned module; it is not yet implemented in `@mvrx/aecs`.

| Option | Type | Default | Description |
|---|---|---|---|
| `model` | `string` | provider default | Override model for this call |
| `tone` | `Tone` | `"professional"` | Writing tone |
| `length` | `Length` | `"standard"` | Response length target |
| `format` | `"text" \| "html"` | `"text"` | Output format |
| `language` | `string` | auto-detect | ISO 639-1 target language |
| `systemPrompt` | `string` | SDK default | Prepend to system instructions |
| `maxTokens` | `number` | `1024` | Cap LLM response tokens |
| `includeAttachments` | `boolean` | `false` | Pass `att.extractedText` from all attachments as additional LLM context |

---
