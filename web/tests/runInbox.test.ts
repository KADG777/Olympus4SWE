import assert from "node:assert/strict";
import test from "node:test";

import { standaloneGates } from "../src/lib/runInbox.ts";

const gate = { run_id: "design", status: "awaiting_human", is_archived: false, ball_holder: "human" as const };

test("count a standalone gate once and keep the conversation as owner of linked rulings", () => {
  const linked = { ...gate, run_id: "linked" };
  assert.deepEqual(standaloneGates([gate, linked, gate], [{ run_id: "linked" }, { run_id: null }]), [gate]);
  assert.deepEqual(standaloneGates([gate], [{ run_id: "design" }]), []);
});

test("do not turn paused or failed runs, archived gates or agent work into approval requests", () => {
  const runs = ["paused", "failed", "completed", "cancelled", "running"]
    .map((status) => ({ ...gate, status, run_id: status }));
  assert.deepEqual(standaloneGates([...runs, { ...gate, is_archived: true }, { ...gate, ball_holder: "agent" }], []), []);
});
