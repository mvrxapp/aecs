import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";

test("the example implementation passes the AECS-1 conformance fixtures through its driver", () => {
  const root = fileURLToPath(new URL("../../../", import.meta.url));
  const result = spawnSync(
    process.execPath,
    ["conformance/run.mjs", "--", process.execPath, "conformance/drivers/typescript.mjs"],
    { cwd: root, encoding: "utf8" },
  );
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.match(result.stdout, / 0 failed, 0 not claimed/);
});
