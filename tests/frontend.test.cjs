const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { URLSearchParams } = require("node:url");
const test = require("node:test");
const path = require("node:path");

// Run the actual page controller with a delayed browser JPEG encoder. This covers
// the end-of-video race that an API-only WebSocket test cannot reproduce.
test("recording playback waits for tracking and restores the user's speed", () => {
  const h = player(), v = h.get("video"), { state, paceRecording } = h.controller;
  Object.assign(state, { active: true, mode: "recording", media: {info: {fps: 30}},
    latest: {seconds: 1}, inFlight: true });
  h.get("showBoxes").checked = true;
  v.playbackRate = 1.25;
  v.currentTime = 1.42;
  paceRecording();
  assert.equal(v.playbackRate, 0);
  state.inFlight = false;
  paceRecording();
  assert.equal(v.playbackRate, 0.5);
  state.latest.seconds = 1.38;
  paceRecording();
  assert.equal(v.playbackRate, 1.25);
  state.latest.seconds = 1;
  paceRecording();
  state.active = false;
  paceRecording();
  assert.equal(v.playbackRate, 1.25);
});

test("switching recordings restores each guide without changing historical counts", async () => {
  const h = player(), { state, useMedia } = h.controller;
  const a = { id: "a", url: "/a", info: {fps: 30}, guide: {
    line_start: [0.25, 0.7], line_end: [0.75, 0.7],
    door_box: [0.2, 0.1, 0.8, 0.8], reverse: true,
  }};
  await useMedia(a);
  assert.equal(state.box, a.guide.door_box);
  h.get("flipButton").onclick();
  await useMedia({id: "b", url: "/b", info: {fps: 30}});
  assert.equal(state.box, null);
  await useMedia(a);
  assert.equal(state.reverse, false);
  assert.equal(state.a[0], 0.25);
  assert.equal(state.box[3], 0.8);
});

function player() {
  const elements = new Map();
  const encoders = [];
  let onVideoFrame;
  let cameraResolve;
  function element() {
    return {
      value: "0",
      textContent: "",
      hidden: false,
      currentTime: 0,
      readyState: 4,
      videoWidth: 640,
      videoHeight: 480,
      paused: false,
      clientWidth: 640,
      clientHeight: 480,
      classList: { add() {}, remove() {}, toggle() {} },
      style: {},
      handlers: {},
      setPointerCapture() {},
      children: [],
      getBoundingClientRect() {
        return {
          top: 0,
          left: 0,
          bottom: this.clientHeight,
          width: this.clientWidth,
          height: this.clientHeight,
        };
      },
      matches() {
        return false;
      },
      append(...items) {
        this.children.push(...items);
      },
      prepend(...items) {
        this.children.unshift(...items);
      },
      replaceChildren(...items) {
        this.children = items;
      },
      setAttribute(k, v) {
        this[k] = v;
      },
      addEventListener(type, callback) {
        this.handlers[type] = callback;
      },
      removeAttribute(k) {
        delete this[k];
      },
      load() {},
      getContext: () => ({ drawImage() {} }),
      toBlob: (callback) => encoders.push(callback),
      pause() {
        this.paused = true;
      },
      async play() {
        this.paused = false;
      },
    };
  }
  const get = (id) => {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  };
  get("targetFps").value = "15";
  get("margin").value = ".015";
  get("model").value = "yolox_tiny";
  get("device").value = "auto";
  get("video").requestVideoFrameCallback = (callback) => {
    onVideoFrame = callback;
  };
  const sockets = [];
  class Socket {
    static OPEN = 1;
    constructor() {
      this.readyState = 1;
      this.sent = [];
      sockets.push(this);
    }
    send(packet) {
      this.sent.push(packet);
    }
    close() {
      this.readyState = 3;
    }
  }
  const saved = {
    source: { id: "media", url: "/test.mp4", info: { fps: 25 } },
    tracking: [],
    events: [],
    timeline: [{ seconds: 0, inflow: 0, outflow: 0, estimated_inside: 0 }],
    summary: {
      name: "Test",
      starting_inside: 0,
      peak_inside: 0,
      estimated_inside: 0,
      inflow: 0,
      outflow: 0,
      status: "complete",
      configuration: { line_start: [0.2, 0.6], line_end: [0.8, 0.6] },
    },
  };
  const context = vm.createContext({
    URLSearchParams,
    structuredClone,
    document: {
      getElementById: get,
      createElement: element,
      createElementNS: element,
      createTextNode: (text) => text,
    },
    window: { addEventListener() {} },
    location: { protocol: "http:", host: "localhost" },
    performance: { now: () => 1000 },
    navigator: {
      mediaDevices: {
        getUserMedia: () =>
          new Promise((resolve) => {
            cameraResolve = resolve;
          }),
      },
    },
    WebSocket: Socket,
    requestAnimationFrame() {},
    setInterval() {},
    clearInterval() {},
    setTimeout() {},
    clearTimeout() {},
    fetch: async () => ({ ok: true, json: async () => saved }),
  });
  vm.runInContext(
    fs.readFileSync(
      path.join(__dirname, "../src/traftrac/web/door-guide.js"),
      "utf8",
    ),
    context,
  );
  vm.runInContext(
    fs.readFileSync(
      path.join(__dirname, "../src/traftrac/web/video-view.js"),
      "utf8",
    ),
    context,
  );
  const source = fs.readFileSync(
    path.join(__dirname, "../src/traftrac/web/app.js"),
    "utf8",
  );
  vm.runInContext(
    fs.readFileSync(
      path.join(__dirname, "../src/traftrac/web/motion.js"),
      "utf8",
    ),
    context,
  );
  vm.runInContext(
    source +
      "\nglobalThis.controller = { DoorGuide, view, setEditing, expandPlayer, videoRect, state, startCount, sampleFrame, finish, cameraMode, openCamera, closeCamera, clock, loadSession, syncReplay, paceRecording, useMedia };",
    context,
  );
  return {
    controller: context.controller,
    encoders,
    sockets,
    get,
    saved,
    videoFrame: (time, frames) =>
      onVideoFrame(time, { presentedFrames: frames }),
    cameraReady: (stream) => cameraResolve(stream),
  };
}

test("portrait full screen fits the whole video and preserves doorway coordinates", () => {
  const { get, controller: c } = player();
  Object.assign(get("video"), { videoWidth: 1392, videoHeight: 1840 });
  Object.assign(get("overlay"), { clientWidth: 3840, clientHeight: 2160 });
  c.expandPlayer(true);
  const r = c.videoRect();
  assert.ok(Math.abs(r.h - 2160) < 1e-6 && r.w > 1633 && r.w < 1635);
  assert.ok(Math.abs(r.x * 2 + r.w - 3840) < 1e-6);
  c.expandPlayer(false);
});
test("video pixels and overlay anchors coincide after zoom, pan and resize", () => {
  const h = player(),
    v = h.get("video"),
    canvas = h.get("overlay"),
    { view } = h.controller;
  Object.assign(v, { videoWidth: 1392, videoHeight: 1840 });
  Object.assign(canvas, { clientWidth: 566.25, clientHeight: 318.52 });
  const near = (x, y) => assert.ok(Math.abs(x - y) < 1e-7);
  view.place([0.35, 0.6], 290, 152, 5);
  const anchor = view.sourceAt(312, 164);
  view.zoomAt(6, 312, 164);
  view.sourceAt(312, 164).forEach((x, i) => near(x, anchor[i]));
  for (const bounds of [
    canvas.getBoundingClientRect(),
    { width: 1920, height: 1080 },
    { width: 330, height: 500 },
  ]) {
    const fit = view.rect(bounds, 1),
      scaled = view.render(bounds);
    const [tx, ty, z] = v.style.transform.match(/-?[\d.]+/g).map(Number);
    const [x, y] = anchor;
    near(
      bounds.width / 2 + tx + z * (fit.x + fit.w * x - bounds.width / 2),
      scaled.x + scaled.w * x,
    );
    near(
      bounds.height / 2 + ty + z * (fit.y + fit.h * y - bounds.height / 2),
      scaled.y + scaled.h * y,
    );
  }
  view.place([0, 0], 1000, 1000, 20);
  assert.equal(view.zoom, 12);
  near(view.rect().x, 0);
  near(view.rect().y, 0);
  view.fit();
  view.render(canvas.getBoundingClientRect());
  assert.equal(v.style.transform, "");
});
test("focused crossing playback and pan preserve calibration, dragging a corner edits source pixels", async () => {
  const h = player(),
    v = h.get("video"),
    c = h.controller,
    canvas = h.get("overlay");
  v.duration = 60;
  h.saved.events = [{ seconds: 22.2, direction: "in" }];
  Object.assign(h.saved.summary.configuration, {
    door_box: [0.3, 0.3, 0.5, 0.5],
    line_start: [0.3, 0.48],
    line_end: [0.5, 0.48],
  });
  await c.loadSession("saved");
  h.get("focusDoor").onclick();
  assert.ok(c.view.zoom > 2);
  const drag = (x, y, dx, dy) => {
    const p = {
      clientX: x,
      clientY: y,
      button: 0,
      pointerId: 1,
      preventDefault() {},
    };
    canvas.handlers.pointerdown(p);
    canvas.handlers.pointermove({ ...p, clientX: x + dx, clientY: y + dy });
    canvas.handlers.lostpointercapture();
  };
  const before = c.videoRect();
  c.setEditing(true);
  h.get("panTool").onclick();
  drag(320, 240, 25, 10);
  const after = c.videoRect();
  assert.ok(Math.abs(after.x - before.x - 25) < 1e-8);
  assert.ok(Math.abs(after.y - before.y - 10) < 1e-8);
  assert.deepEqual(c.state.box, [0.3, 0.3, 0.5, 0.5]);
  h.get("panTool").onclick();
  drag(after.x + 0.3 * after.w, after.y + 0.3 * after.h, 5, 6);
  assert.ok(Math.abs(c.state.box[0][0] - 0.3 - 5 / after.w) < 1e-8);
  assert.ok(Math.abs(c.state.box[0][1] - 0.3 - 6 / after.h) < 1e-8);
  await h.get("events").children[0].children[0].onclick();
  assert.equal(v.currentTime, 20.2);
  assert.equal(v.controls, false);
  assert.deepEqual(c.videoRect(), after);
  h.get("fitView").onclick();
  assert.equal(v.controls, true);
  h.get("zoomIn").onclick();
  await c.cameraMode();
  assert.equal(c.view.zoom, 1);
  assert.equal(h.get("zoomPlayback").hidden, true);
});
test("door handles rotate, move and resize a finite threshold", () => {
  const D = player().controller.DoorGuide,
    w = 600,
    h = 900;
  let g = D.toggle({ line_start: [0.3, 0.6], line_end: [0.7, 0.6] }, w, h);
  const drag = (p, q, key) => {
    const handle = D.pick(g, p, w, h);
    assert.equal(handle.key, key);
    g = D.move(handle, q, w, h);
    for (const pt of [g.line_start, g.line_end])
      assert.ok(D.contains(g.door_box, pt));
  };
  drag([0.5, 0.6], [0.5, 0.7], "center");
  drag([0.5, 0.7 - 34 / h], [0.6, 0.7], "arrow");
  assert.ok(D.direction(g, w, h)[0] > 0.999);
  drag([0.3, 0.48], [0.2, 0.41], "0");
  drag([0.25, 0.46], [0, 0], "move");
  assert.equal(g.door_box[0][0], 0);
});

test("dragging any one corner preserves the other three and follows the angled edge", () => {
  const D = player().controller.DoorGuide;
  const legacy = {
    door_box: [0.2, 0.2, 0.8, 0.8],
    line_start: [0.2, 0.65],
    line_end: [0.8, 0.65],
  };
  const initial = D.corners(legacy.door_box);
  for (const [i, p] of initial.entries()) {
    const handle = D.pick(legacy, p, 640, 480);
    assert.equal(handle.key, String(i));
    const g = D.move(handle, [p[0] - 0.08, p[1] - 0.05], 640, 480);
    for (let j = 0; j < 4; j++)
      if (j !== i) assert.deepEqual([...g.door_box[j]], [...initial[j]]);
    assert.ok(
      D.contains(g.door_box, g.line_start) &&
        D.contains(g.door_box, g.line_end),
    );
    if (i < 2) {
      assert.equal(g.line_start[1], 0.65);
      assert.equal(g.line_end[1], 0.65);
    } else assert.notEqual(g.line_start[1], g.line_end[1]);
    assert.equal(D.move(handle, initial[(i + 2) % 4], 640, 480), null);
    for (const key of ["center", "arrow"]) {
      const update = D.move({ key, g, p }, [0.36, 0.45], 640, 480);
      assert.ok(
        D.contains(g.door_box, update.line_start) &&
          D.contains(g.door_box, update.line_end),
      );
    }
  }
});
async function start(harness, info) {
  harness.controller.state.media = { id: "media", info };
  await harness.controller.startCount();
  const socket = harness.sockets[0];
  socket.onopen();
  socket.sent.length = 0;
  await socket.onmessage({
    data: JSON.stringify({ type: "ready", session_id: "session" }),
  });
  return socket;
}

test("original recording frames drain before sending finish", async () => {
  const h = player(),
    socket = await start(h, { fps: 25 });
  h.controller.sampleFrame();
  assert.equal(JSON.parse(socket.sent[0]).type, "playhead");
  assert.equal(h.encoders.length, 0);
  const finished = h.controller.finish(true);
  await socket.onmessage({
    data: JSON.stringify({
      type: "frame",
      native: true,
      seconds: 0,
      boxes: [],
      events: [],
      inside: 0,
      inflow: 0,
      outflow: 0,
    }),
  });
  assert.equal(socket.sent.length, 1);
  await socket.onmessage({ data: JSON.stringify({ type: "caught_up" }) });
  assert.equal(JSON.parse(socket.sent[1]).type, "finish");
  await socket.onmessage({
    data: JSON.stringify({ type: "finished", session_id: "session" }),
  });
  await finished;
});

test("finish during JPEG encoding drains the last frame, then saves exactly once", async () => {
  const h = player();
  const socket = await start(h);
  h.controller.sampleFrame();
  const finished = h.controller.finish(true);
  assert.equal(socket.sent.length, 0);
  await h.encoders[0]({ arrayBuffer: async () => new ArrayBuffer(3) });
  assert.equal(typeof socket.sent[0], "object");
  await socket.onmessage({
    data: JSON.stringify({
      type: "frame",
      seconds: 0,
      boxes: [],
      events: [],
      inside: 0,
      inflow: 0,
      outflow: 0,
    }),
  });
  h.controller.finish(true);
  assert.equal(socket.sent.length, 2);
  assert.deepEqual(JSON.parse(socket.sent[1]), {
    type: "finish",
    complete: true,
  });
  await socket.onmessage({
    data: JSON.stringify({ type: "finished", session_id: "session" }),
  });
  await finished;
  assert.equal(h.controller.state.finishing, false);
  assert.equal(h.controller.state.reviewing, true);
});

test("slow inference cannot queue another video frame", async () => {
  const h = player();
  const socket = await start(h);
  h.controller.sampleFrame();
  h.get("video").currentTime = 1;
  h.controller.sampleFrame();
  assert.equal(h.encoders.length, 1);
  await h.encoders[0]({ arrayBuffer: async () => new ArrayBuffer(3) });
  h.controller.sampleFrame();
  assert.equal(h.encoders.length, 1);
  assert.equal(socket.sent.length, 1);
});

test("an encoder failure still releases a pending finish", async () => {
  const h = player();
  const socket = await start(h);
  h.controller.sampleFrame();
  h.controller.finish(false);
  await h.encoders[0](null);
  assert.deepEqual(JSON.parse(socket.sent[0]), {
    type: "finish",
    complete: false,
  });
});

test("display FPS counts presented video frames when JavaScript callbacks are skipped", () => {
  const h = player();
  h.videoFrame(1000, 10);
  h.videoFrame(2000, 35);
  assert.equal(h.controller.state.displayFps, 25);
});

test("switching to a camera clears the old recording count and idle clock", async () => {
  const h = player();
  h.controller.state.peak = 20;
  h.controller.state.inflow = 20;
  await h.controller.cameraMode();
  assert.equal(h.controller.state.peak, 0);
  assert.equal(h.controller.state.inflow, 0);
  assert.equal(h.controller.clock(), 0);
  assert.equal(h.get("frameStats").textContent, "No video open");
});

test("a camera permission result arriving after cancellation releases the stream", async () => {
  const h = player();
  let stopped = 0;
  const opening = h.controller.openCamera();
  h.controller.closeCamera();
  h.cameraReady({
    getTracks: () => [
      {
        stop: () => {
          stopped++;
        },
      },
    ],
  });
  await opening;
  assert.equal(stopped, 1);
  assert.equal(h.controller.state.stream, null);
});

test("a saved webcam count retains its duration without a replay video", async () => {
  const h = player();
  h.saved.source = null;
  h.saved.summary.duration_seconds = 123;
  await h.controller.loadSession("saved", false);
  assert.equal(h.controller.clock(), 123);
});

test("every saved crossing plays with two seconds of lead-in, clamped at zero", async () => {
  const h = player(),
    v = h.get("video");
  h.saved.events = [
    { seconds: 1, direction: "out" },
    { seconds: 8.75, direction: "in" },
  ];
  v.duration = 60;
  await h.controller.loadSession("saved", true);
  assert.equal(h.get("eventTotal").textContent, "0 of 2");
  const buttons = h.get("events").children.map((row) => row.children[0]);
  v.pause();
  await buttons[1].onclick();
  assert.equal(v.paused, false);
  assert.equal(v.currentTime, 6.75);
  await buttons[0].onclick();
  assert.equal(v.currentTime, 0);
  assert.equal(buttons[0]["aria-label"], "Replay Out at 00:01.0");
});
test("replay preserves rows and animates only new arrivals, including simultaneous crossings", async () => {
  const h = player(),
    v = h.get("video"),
    list = h.get("events");
  h.saved.events = [3, 7, 21.6, 22.2, 31.6, 31.6].map((seconds, i) => ({
    seconds,
    direction: i === 5 ? "out" : "in",
  }));
  await h.controller.loadSession("saved");
  const rows = list.children.slice(),
    animations = [];
  rows.forEach((row, i) => {
    row.classList.add = () => animations.push(i);
  });
  function at(t) {
    v.currentTime = t;
    h.controller.syncReplay();
  }
  v.paused = false;
  v.seeking = true;
  at(21.6);
  v.seeking = false;
  for (const t of [21.9, 22.1, 22.2, 22.3, 31, 31.6, 32]) at(t);
  assert.deepEqual(animations, [3, 4, 5]);
  assert.equal(list.children.length, 6);
  rows.forEach((row, i) => assert.equal(list.children[i], row));
  assert.equal(rows[5]["aria-current"], "time");
  assert.equal(h.get("eventTotal").textContent, "6 of 6");
  at(21.8);
  assert.equal(rows[5]["aria-current"], undefined);
  assert.equal(rows[2]["aria-current"], "time");
  assert.equal(h.get("eventTotal").textContent, "3 of 6");
  at(0);
  assert.equal(rows[2]["aria-current"], undefined);
  assert.deepEqual(animations, [3, 4, 5]);
});

test("opening a saved recording shows the count at its initial playhead", async () => {
  const h = player();
  h.saved.summary.estimated_inside = 2;
  h.saved.summary.inflow = 4;
  h.saved.summary.outflow = 2;
  h.saved.timeline.push({
    seconds: 40,
    inflow: 4,
    outflow: 2,
    estimated_inside: 2,
  });
  await h.controller.loadSession("saved", true);
  assert.equal(h.controller.state.inside, 0);
  assert.equal(h.controller.state.inflow, 0);
  assert.equal(h.controller.state.timeline.at(-1).estimated_inside, 2);
});
