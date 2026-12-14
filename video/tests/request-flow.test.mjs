import assert from "node:assert/strict";
import test from "node:test";
import { requestAt } from "../src/request-flow.ts";

// Real seconds from the architecture cut, including the subsequent failure replay.
const checkpoints = [
  [0, "client"],
  [1, "gateway"],
  [2.6, "queued"],
  [5, "running"],
  [7.5, "idle"],
  [9.7, "failed"],
  [11, "pending"],
  [13, "pending"],
  [14.5, "reclaimed"],
  [15, "reclaimed"],
  [16.4, "saved"],
  [17.5, "acked"],
  [18.5, "result"],
];

for (const [seconds, phase] of checkpoints) {
  test(`at ${seconds}s the request is in phase ${phase}`, () => {
    assert.equal(requestAt(seconds).phase, phase);
  });
}

test("the same job is recovered and returned to the client", () => {
  const { jobId } = requestAt(0);
  assert.ok(jobId != null && String(jobId).trim().length > 0);
  for (const [seconds] of checkpoints) {
    assert.equal(requestAt(seconds).jobId, jobId, `identity changed at ${seconds}s`);
  }
});

test("revisiting the pending frame after delivery gives the same state", () => {
  const pending = structuredClone(requestAt(11));
  requestAt(18.5);
  assert.deepEqual(requestAt(11), pending);
});

for (const seconds of [undefined, NaN, Infinity, -Infinity]) {
  test(`invalid time ${seconds} cannot imply a successful delivery`, () => {
    let state;
    try {
      state = requestAt(seconds);
    } catch (error) {
      assert.ok(error instanceof TypeError || error instanceof RangeError);
      return;
    }
    assert.equal(state.phase, "client");
  });
}
