---
title: "Appendix A: Package Exports"
---


> **Implementation note:** this appendix documents the target export surface for the
> full SDK described in this document. Today `@mvrx/aecs` (core) and the
> `/attachments`, `/content`, `/decisions`, `/parse`, `/thread`, `/threading`, `/types`,
> `/wrappers` and `/schema` subpaths are published. Of the exports listed below, only
> `parse()`, `NormalizedEmail`, `EmailThread` and the wrappers exist, plus the threading,
> content-level, decision-model and `buildAttachmentContext()` helpers. `sendEmail`, `d1Init`,
> `d1Store`, `getThread`, `getMessage`, `listMessages`, `evaluateRules`, `Rule`, `Action`,
> `Condition`, `OutboundEmail`, the processors and `attachmentsForAI()` under
> `/attachments`, and the `/providers`, `/transports`, `/relay`, `/tools`, `/ai-tools` and
> `/compose` subpaths are roadmap; see the Implementation Status note near the top of
> this document.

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
