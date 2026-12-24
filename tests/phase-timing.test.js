import assert from "node:assert/strict";
import test from "node:test";
import { phaseTimingPanel } from "../src/lib/phase-timing.js";

test("phase panel shows exclusive wall time and supports legacy summaries", () => {
  const escape = text => text.replaceAll("<", "&lt;");
  assert.equal(phaseTimingPanel(null, escape), "");
  const panel = phaseTimingPanel({
    iteration: 42, status: "complete", iteration_total_seconds: 4,
    phase_seconds: { selfplay: 3, "<other>": 1 }, inclusive_phase_seconds: { nested: 6 }
  }, escape);
  assert.match(panel, /75\.0%/);
  assert.match(panel, /25\.0%/);
  assert.match(panel, /&lt;other>/);
  assert.doesNotMatch(panel, /nested/);
});
