const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { URLSearchParams } = require("node:url");
const test = require("node:test");
const path = require("node:path");

// Run the actual page controller with a delayed browser JPEG encoder. This covers
// the end-of-video race that an API-only WebSocket test cannot reproduce.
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
      append() {},
      replaceChildren() {},
      setAttribute() {},
      addEventListener() {},
      removeAttribute() {},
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
      "\nglobalThis.controller = { state, startCount, sampleFrame, finish, cameraMode, openCamera, closeCamera, clock, loadSession };",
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
