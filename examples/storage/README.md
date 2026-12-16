# Storage examples

Schemas and code for storing AECS `NormalizedEmail` objects, following the
[storage and indexing guide](../../guides/storage.md). These are examples, not part of the
specification: AECS-1 says nothing about storage, and conformance does not depend on any
of this. The docs site has a page for each: <https://owenob1.github.io/aecs-1/storage/>.

| File | What it is | Tested here |
|---|---|---|
| [`to-rows.mjs`](./to-rows.mjs) | Maps a `NormalizedEmail` to hot/warm/derived rows and object-storage blobs | Yes |
| [`sqlite.sql`](./sqlite.sql) | Schema for SQLite and Cloudflare D1 | Yes, applied in `node:sqlite` |
| [`sqlite-queries.sql`](./sqlite-queries.sql) | Named store and read statements for SQLite / D1 | Yes, every query, plus a no-table-scan check |
| [`cloudflare-worker.ts`](./cloudflare-worker.ts) | Email Worker: parse → R2 + D1 batch (+ optional Vectorize) | No: not run in the Workers runtime |
| [`postgresql.sql`](./postgresql.sql) | Schema and queries for PostgreSQL 13+ | Checked by hand against PostgreSQL (PGlite); not in CI |
| [`mysql.sql`](./mysql.sql) | Schema and queries for MySQL 8.0.19+ | No |
| [`mongodb.js`](./mongodb.js) | Collections, indexes and queries for MongoDB 6+ | No |
| [`dynamodb.md`](./dynamodb.md) | Single-table design for DynamoDB | No |

## Status and limitations

These files show the storage architecture from the storage and indexing guide. They are a starting
point, not a finished storage integration.

- **Reference examples, not a library.** Nothing here is exported from `@mvrx/aecs`. The
  SDK helpers that would wrap them (`d1Init`, `d1Store`, `getThread`, `getMessage`,
  `listMessages`, TypeScript SDK guide §3.7 to 3.8) are still **planned**, not implemented.
- **Tested:** `to-rows.mjs`, `sqlite.sql` and `sqlite-queries.sql` run in this repo's test
  suite against `node:sqlite`. `postgresql.sql` was checked once by hand against PGlite.
- **Not tested:** `cloudflare-worker.ts` has not been run in the Workers runtime (it needs
  D1, R2, Vectorize and Email Routing bindings). `mysql.sql`, `mongodb.js` and `dynamodb.md`
  have not been run against a server.
- **Not covered:** schema migrations after the first version, retention and deletion jobs,
  backfills, retries and dead-letter handling, access control, encryption at rest, and
  search-ranking tuning. Your application owns these.
- **Input:** `toRows()` accepts any AECS-1-conformant object. Only `messageId` and
  `threadId` are required; omitted or `null` fields become empty arrays or `null` columns.
  It throws a `TypeError` if either required field is missing.

## Run the checks

The tested files run in the TypeScript example's test suite,
[`examples/typescript/test/storage.test.mjs`](../typescript/test/storage.test.mjs). It also
checks that each docs page under `docs/src/content/docs/storage/` embeds its example file
verbatim, so the docs and the files cannot drift apart. From the repository root, with
Node 22 (for `node:sqlite`):

```bash
pnpm install --frozen-lockfile
pnpm build
pnpm test
```

If you change a file here, update the matching docs page in the same change.

## Layout

- **Hot** `aecs_messages`: one small row per message with `forai`. Every list, thread and
  LLM query reads only this.
- **Warm** `aecs_bodies`: `text` and `clean`, read when one message is opened.
- **Cold** object storage: `raw.eml`, `body.html`, attachment bytes, under `blob_prefix`.
- **Derived**: participants, references, thread summaries, attachment metadata.
- Keys: `(mailbox_id, message_key)`, where `message_key` is SHA-256 of the Message-ID.
