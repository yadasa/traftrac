const { test } = require("node:test");
const assert = require("node:assert/strict");
const d = require("../src/traftrac/web/dashboard-utils.js");
test("layout restores known cameras and keeps new cameras in source order", () => {
  assert.deepEqual(
    d
      .ordered([{ id: "a" }, { id: "b" }, { id: "c" }], ["gone", "b"])
      .map((c) => c.id),
    ["b", "a", "c"],
  );
  assert.deepEqual(
    d.preferences({ order: ["a", null, "a", 2], labels: false }).order,
    ["a"],
  );
  assert.equal(d.preferences(null).labels, true);
});
test("timeline cursor chooses the observation at or before the cursor", () => {
  const rows = [
    { seconds: 0, inside: 2 },
    { seconds: 10, inside: 4 },
    { seconds: 10, inside: 5 },
    { seconds: 20, inside: 3 },
  ];
  assert.equal(d.atTime(rows, 9).inside, 2);
  assert.equal(d.atTime(rows, 10).inside, 5);
  assert.equal(d.atTime(rows, 100).inside, 3);
  assert.equal(d.atTime([], 5), undefined);
});
test("health distinguishes ended playback, stale online frames, and low inference rate", () => {
  assert.equal(d.health({ status: "ended" }, true).level, "idle");
  assert.equal(
    d.health({ status: "online", age_ms: 2000, tracking_fps: 15 }, true).text,
    "Frames delayed",
  );
  assert.equal(
    d.health({ status: "online", age_ms: 20, tracking_fps: 3 }, true).text,
    "Slow tracking",
  );
  assert.equal(d.health({ status: "reconnecting" }, true).text, "Offline");
});
