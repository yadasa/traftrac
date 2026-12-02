const assert = require("node:assert/strict");
const test = require("node:test");
const { TrackSmoother } = require("../src/traftrac/web/motion.js");
const box = (x) => [{ id: 1, box: [x, 0.2, x + 0.2, 0.8] }];
const deviation = (values) => {
  const mean = values.reduce((a, b) => a + b) / values.length;
  return Math.sqrt(
    values.reduce((a, b) => a + (b - mean) ** 2, 0) / values.length,
  );
};

test("stationary detector jitter is reduced without changing observation IDs", () => {
  const smooth = new TrackSmoother(),
    raw = [],
    shown = [];
  for (let i = 0; i < 240; i++) {
    const time = i / 60;
    if (i % 4 === 0) {
      const x = 0.3 + (i % 8 === 0 ? 0.012 : -0.012);
      smooth.update(box(x), time);
      if (i > 60) raw.push(x);
    }
    const b = smooth.at(time)[0];
    if (i > 60) {
      assert.equal(b.id, 1);
      shown.push(b.box[0]);
    }
  }
  assert.ok(deviation(shown) < deviation(raw) * 0.4);
});

test("moving tracks remain responsive and missing tracks expire", () => {
  const smooth = new TrackSmoother();
  let last;
  for (let i = 0; i < 240; i++) {
    if (i % 4 === 0) smooth.update(box(0.1 + (i / 60) * 0.1), i / 60);
    last = smooth.at(i / 60)[0];
  }
  assert.ok(Math.abs(last.box[0] - (0.1 + (239 / 60) * 0.1)) < 0.05);
  assert.equal(smooth.at(5).length, 0);
});

test("shared view labels survive smoothing independently of camera-local IDs", () => {
  const smooth = new TrackSmoother();
  smooth.update([{ id: 8, global_id: 2, box: [0.2, 0.2, 0.4, 0.8] }], 0);
  assert.equal(smooth.at(0)[0].global_id, 2);
  smooth.update([{ id: 8, global_id: 3, box: [0.21, 0.2, 0.41, 0.8] }], 0.1);
  assert.equal(smooth.at(0.1)[0].global_id, 3);
});
