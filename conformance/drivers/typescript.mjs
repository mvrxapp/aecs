#!/usr/bin/env node
// Conformance driver for the example TypeScript implementation (@mvrx/aecs).
// Protocol: specs/conformance/DRIVER.md. Build first: pnpm build (at the repository root).
import { createInterface } from "node:readline";
import {
  deriveForAI,
  extractMessageIds,
  normalizeDate,
  normalizeText,
  parse,
  removeInvisibleCharacters,
  resolveThreadIdWithSource,
  stripQuotedChains,
  stripSignature,
} from "../../examples/typescript/dist/index.js";

async function handle(request) {
  switch (request.op) {
    case "threadId": {
      const date = normalizeDate(request.date ?? null);
      return resolveThreadIdWithSource({
        messageId: request.messageId ?? null,
        inReplyTo: request.inReplyTo ?? null,
        references: (request.references ?? []).flatMap((ref) => extractMessageIds(ref)),
        from: request.from ?? null,
        subject: request.subject ?? null,
        date: date.date,
      });
    }
    case "extractIds":
      return { ids: extractMessageIds(request.value ?? null) };
    case "date": {
      const { date, timestamp } = normalizeDate(request.value ?? null);
      return { metadataDate: date, metadataTimestamp: timestamp };
    }
    case "normalize": {
      const email = await parse(Buffer.from(request.rawBase64, "base64"));
      return { email: JSON.parse(JSON.stringify(email)) };
    }
    case "clean": {
      const text = normalizeText(request.text);
      let clean = removeInvisibleCharacters(normalizeText(stripSignature(stripQuotedChains(text))));
      if (!clean && text.trim()) clean = text;
      return { clean: clean || null, forAI: deriveForAI(clean || null).forAI };
    }
    default:
      return { unsupported: true };
  }
}

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of lines) {
  if (!line.trim()) continue;
  let response;
  try {
    response = await handle(JSON.parse(line));
  } catch (error) {
    response = { error: error instanceof Error ? error.message : String(error) };
  }
  process.stdout.write(`${JSON.stringify(response)}\n`);
}
