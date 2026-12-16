---
title: "Appendix A: Example (Reply in a Thread)"
---


A reply after thread reconciliation (`thread.position` is `1`; an isolated parse would give `null`).

```json
{
  "messageId": "reply789@mail.example.com",
  "threadId": "root456@mail.example.com",
  "metadata": {
    "from": { "name": "Bob", "email": "bob@example.com" },
    "sender": null,
    "replyTo": [],
    "to": [{ "name": "Alice", "email": "alice@example.com" }],
    "cc": [],
    "bcc": [],
    "subject": "Re: Project update",
    "date": "2026-06-29T14:32:00Z",
    "timestamp": 1782743520,
    "receivedAt": "2026-06-29T14:32:04Z",
    "autoSubmitted": null,
    "listId": null
  },
  "content": {
    "rawFull": "From: Bob <bob@example.com>\r\nTo: Alice <alice@example.com>\r\nSubject: Re: Project update\r\nDate: Mon, 29 Jun 2026 14:32:00 +0000\r\nMessage-ID: <reply789@mail.example.com>\r\nIn-Reply-To: <root456@mail.example.com>\r\nReferences: <root456@mail.example.com>\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\nThanks Alice, looks good to me. Let's go ahead.\r\n\r\nOn Mon, 29 Jun 2026 at 09:00, Alice <alice@example.com> wrote:\r\n> Hi Bob, just wanted to share the latest project update.\r\n> Everything is on track for the Thursday deadline.\r\n>\r\n> -- \r\n> Alice Smith | Product Lead",
    "rawFullEncoding": "utf8",
    "html": null,
    "text": "Thanks Alice, looks good to me. Let's go ahead.\n\nOn Mon, 29 Jun 2026 at 09:00, Alice <alice@example.com> wrote:\n> Hi Bob, just wanted to share the latest project update.\n> Everything is on track for the Thursday deadline.\n>\n> -- \n> Alice Smith | Product Lead",
    "clean": "Thanks Alice, looks good to me. Let's go ahead.",
    "forAI": "Thanks Alice, looks good to me. Let's go ahead.",
    "segments": [
      { "id": "s0", "kind": "authored", "text": "Thanks Alice, looks good to me. Let's go ahead." }
    ]
  },
  "thread": {
    "position": 1,
    "inReplyTo": "root456@mail.example.com",
    "references": ["root456@mail.example.com"],
    "threadIdSource": "references"
  },
  "attachments": [],
  "signals": { "isReply": true, "isForward": false, "hasListUnsubscribe": false },
  "processing": {
    "processedAt": "2026-06-29T14:32:05Z",
    "specVersion": "1.2",
    "producer": { "name": "example-producer", "version": "1.0.0" },
    "textSource": "text/plain",
    "cleanFallback": false,
    "forAITruncated": false,
    "warnings": []
  }
}
```

`text` keeps the quoted history with LF line endings. `clean` and `forAI` keep only Bob's reply, because the quoted lines follow the last authored line ([§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) rule 2).

---
