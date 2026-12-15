---
title: "Appendix A: Package Exports"
---


> **Implementation note:** this appendix documents the target export surface for the
> full SDK described in this document. Today, only `@mvrx/aecs` (core) and the
> `@mvrx/aecs/adapters`, `@mvrx/aecs/content`, `@mvrx/aecs/thread`,
> `@mvrx/aecs/threading`, `@mvrx/aecs/wrappers`, and `@mvrx/aecs/types` subpaths are
> published, and only the `parse()`/`NormalizedEmail`/`EmailThread`/threading/content-level/
> wrapper exports listed under `@mvrx/aecs` below actually exist. `sendEmail`, `d1Init`,
> `d1Store`, `getThread`, `getMessage`, `listMessages`, `evaluateRules`, `Rule`, `Action`,
> `Condition`, `OutboundEmail`, and every other subpath below (`/providers`, `/transports`,
> `/relay`, `/tools`, `/ai-tools`, `/compose`, `/attachments`) are roadmap — see the
> Implementation Status note near the top of this document.

```
@mvrx/aecs              — parse(), sendEmail(), d1Init(), d1Store(), getThread(),
                          getMessage(), listMessages(), evaluateRules(),
                          NormalizedEmail, EmailThread, OutboundEmail, Rule, Action, Condition

@mvrx/aecs/providers    — cfProvider, openaiProvider, anthropicProvider, geminiProvider,
                          mistralProvider, azureProvider, ollamaProvider, openaiCompatProvider

@mvrx/aecs/transports   — cfTransport, smtpTransport, EmailTransport (interface)

@mvrx/aecs/relay          — UserRelay (DO class), publishEvent(), relayRouter(), MailEvent

@mvrx/aecs/tools        — deterministic tools: extractAddresses, detectIntent,
                          requiresReply, extractDates, extractLinks

@mvrx/aecs/ai-tools     — AI analysis: summarize, classify, extractAction,
                          sentiment, extractEntities, ask;
                          all accept includeAttachments?: boolean

@mvrx/aecs/compose      — compose.draft, reply, replyToThread, improve, tone,
                          shorten, expand, suggestSubjects, translate, send;
                          all accept includeAttachments?: boolean;
                          createCompose() for custom strategies

@mvrx/aecs/attachments  — AttachmentProcessor, attachmentsForAI(),
                          processors.chain, storeToR2, pdfToText, ocr,
                          transcribe, cfPdfExtractor, runOcr, runTranscribe

@mvrx/aecs/wrappers     — wrappers.xml, markdown, block; ForAIWrapper (interface)

@mvrx/aecs/thread       — EmailThread (also re-exported from main)
```

---
