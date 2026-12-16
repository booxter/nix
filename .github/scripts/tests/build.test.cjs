"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { build } = require("../build.cjs");

test("builds reject options and non-local installables", async () => {
  for (const value of [[], ["--impure"], ["github:example/repo"], "command"]) {
    await assert.rejects(
      build({}, JSON.stringify(value)),
      /local flake targets/,
    );
  }
});
