#!/usr/bin/env node
// Copy the JSON Schema and conformance fixtures from the repository's specs/ into this
// package, so the published package ships them (package.json "files" and the "./schema"
// export) without reaching outside the package directory. The copies are build output.
import { cpSync, rmSync } from "node:fs";

const from = new URL("../../../specs/", import.meta.url);
const to = new URL("../specs/", import.meta.url);
rmSync(to, { recursive: true, force: true });
for (const dir of ["schema", "conformance"]) {
  cpSync(new URL(`${dir}/`, from), new URL(`${dir}/`, to), { recursive: true });
}
