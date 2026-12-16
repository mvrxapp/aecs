---
title: "3. NormalizedEmail Schema"
---


Overview. Every property except `messageId` and `threadId` is optional. Types and nullability are defined in [§4](/aecs-1/specs/aecs-1/06-field-definitions/) and in `specs/schema/normalized-email.schema.json`.

```json
{
  "messageId": "string",
  "threadId": "string",

  "metadata": {
    "from":      "Address | null",
    "sender":    "Address | null",
    "replyTo":   ["Address"],
    "to":        ["Address"],
    "cc":        ["Address"],
    "bcc":       ["Address"],
    "subject":   "string | null",
    "date":      "string | null",
    "timestamp": "integer | null",
    "receivedAt": "string | null",
    "autoSubmitted": "string | null",
    "listId":    "string | null"
  },

  "content": {
    "rawFull":  "string | null",
    "rawFullEncoding": "\"utf8\" | \"base64\" | null",
    "raw":      "string | null",
    "html":     "string | null",
    "text":     "string | null",
    "clean":    "string | null",
    "forAI":    "string | null",
    "segments": [{ "id": "string", "kind": "string", "text": "string" }]
  },

  "thread": {
    "position":   "integer | null",
    "inReplyTo":  "string | null",
    "references": ["string"],
    "threadIdSource": "string | null"
  },

  "attachments": [
    {
      "id":          "string | null",
      "filename":    "string",
      "contentType": "string",
      "size":        "integer",
      "cid":         "string | null"
    }
  ],

  "signals": {
    "isReply":   "boolean | null",
    "isForward": "boolean | null",
    "hasListUnsubscribe": "boolean | null"
  },

  "security": {
    "verifiedAt":   "string | null",
    "verifier":     "string | null",
    "sourceDigest": { "alg": "string", "value": "string" },
    "authResults":  [{ "method": "string", "result": "string" }],
    "signatures":   [{ "format": "string", "result": "string" }],
    "encryption":   { "wasEncrypted": "boolean" }
  },

  "processing": {
    "processedAt":    "string",
    "specVersion":    "string",
    "producer":       { "name": "string", "version": "string" },
    "textSource":     "\"text/plain\" | \"text/html\" | null",
    "cleanFallback":  "boolean",
    "forAITruncated": "boolean",
    "warnings":       ["string"]
  }
}
```

---
