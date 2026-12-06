const motion = new TrackSmoother();
const $ = (id) => document.getElementById(id);
const video = $("video"),
  canvas = $("overlay"),
  ctx = canvas.getContext("2d");
const capture = document.createElement("canvas"),
  captureCtx = capture.getContext("2d");
const view = new VideoView(video, canvas);
const state = {
  mode: "recording",
  media: null,
  stream: null,
  socket: null,
  active: false,
  preparing: false,
  inFlight: false,
  finishing: false,
  editing: false,
  drag: null,
  reverse: false,
  a: [0.2, 0.6],
  b: [0.8, 0.6],
  latest: null,
  previous: null,
  tracking: [],
  events: [],
  timeline: [],
  initial: 0,
  inside: 0,
  inflow: 0,
  outflow: 0,
  peak: 0,
  startClock: 0,
  lastSent: -1,
  sequence: 0,
  sessionId: null,
  reviewing: false,
  internalSeek: false,
  sourceFps: 0,
  displayFps: 0,
  trackingFps: 0,
  resultTimes: [],
  frameTimes: [],
  lastChart: 0,
  frameSourceTime: -1,
  finishPromise: null,
  finishResolve: null,
  finishSent: false,
  cameraRequest: 0,
  cameraOpening: false,
  savedLive: false,
  savedDuration: 0,
};

async function api(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = "Request failed.";
    try {
      const data = await response.json();
      message = data.detail || message;
    } catch {
      /* no JSON */
    }
    throw new Error(message);
  }
  return response.json();
}
const jsonPost = (data) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});
function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
  $("notice").classList.toggle("error", error);
}
let toastTimer;
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 4500);
}
function status(message, running = false) {
  $("status").replaceChildren(
    Object.assign(document.createElement("i"), {}),
    document.createTextNode(message),
  );
  $("status").classList.toggle("running", running);
}
function timeLabel(seconds) {
  const value = Math.max(0, Math.floor(seconds || 0));
  return `${Math.floor(value / 60)
    .toString()
    .padStart(2, "0")}:${(value % 60).toString().padStart(2, "0")}`;
}
function setNumber(id, value) {
  const element = $(id);
  if (element.textContent === String(value)) return;
  element.textContent = value;
  element.classList.remove("changed");
  void element.offsetWidth;
  element.classList.add("changed");
}
function numbers(inside, entered, exited) {
  state.inside = inside;
  state.inflow = entered;
  state.outflow = exited;
  state.peak = Math.max(state.peak, inside);
  updateStageCounts();
  setNumber("inside", inside);
  setNumber("inflow", entered);
  setNumber("outflow", exited);
  setNumber("peak", state.peak);
  if (inside < 0)
    notice(
      "The estimate is below zero. Check the starting count and the direction of the line.",
    );
}
function updateStageCounts() {
  $("stageCounts").textContent =
    state.active || state.reviewing
      ? state.inside +
        " inside · " +
        state.inflow +
        " in · " +
        state.outflow +
        " out"
      : "";
}
function buttons() {
  const ready =
    !state.importing &&
    !video.error &&
    video.readyState >= 2 &&
    (state.mode === "recording" ? !!state.media : !!state.stream);
  $("expandPlayer").hidden = !ready && !state.expanded;
  $("viewTools").hidden = !ready;
  updateViewControls();
  updateStageCounts();
  $("startButton").disabled =
    !ready || state.active || state.preparing || state.finishing;
  $("startButton").hidden = state.active || state.preparing;
  $("stopButton").hidden = !state.active && !state.preparing;
  $("stopButton").textContent = state.preparing ? "Cancel" : "Finish count";
  $("lineButton").disabled = !ready || state.active || state.preparing;
  $("boxButton").disabled = $("lineButton").disabled;
  $("flipButton").disabled = $("lineButton").disabled;
  $("initialInside").disabled = state.active || state.preparing;
  $("sessionName").disabled = state.active || state.preparing;
  $("cameraSelect").disabled =
    state.active || state.preparing || state.finishing;
  $("openCamera").disabled = state.cameraOpening;
  for (const id of [
    "recordingTab",
    "cameraTab",
    "fileInput",
    "sampleButton",
    "pathButton",
    "historyNav",
  ])
    $(id).disabled =
      !!state.importing || state.active || state.preparing || state.finishing;
  $("stageBadge").hidden = !ready;
  $("stageBadge").textContent = state.active
    ? state.mode === "camera"
      ? "● Live count"
      : "● Counting"
    : state.reviewing
      ? "Saved count"
      : "Preview · counting off";
}
function clock() {
  if (state.savedLive) return state.savedDuration;
  return state.mode === "camera"
    ? state.active
      ? Math.max(0, (performance.now() - state.startClock) / 1000)
      : Math.max(0, state.lastSent)
    : video.currentTime;
}
function expandPlayer(open) {
  if (open !== state.expanded) {
    if (open) $("stage").append($("viewTools"), $("gateTools"));
    else $("playerFooter").prepend($("viewTools"), $("gateTools"));
  }
  state.expanded = open;
  $("stage").classList.toggle("expanded", open);
  $("expandPlayer").textContent = open ? "Exit full screen" : "Full screen";
  buttons();
}
$("expandPlayer").onclick = async () => {
  const stage = $("stage");
  if (state.expanded) {
    if (document.fullscreenElement === stage) await document.exitFullscreen();
    else expandPlayer(false);
    return;
  }
  // Expand the shared coordinate space, including the gate and count.
  expandPlayer(true);
  if (stage.requestFullscreen && document.fullscreenEnabled) {
    try {
      await stage.requestFullscreen();
    } catch {
      /* Remain expanded in the window if the host denies full screen. */
    }
  }
};
window.addEventListener("fullscreenchange", () =>
  expandPlayer(document.fullscreenElement === $("stage")),
);
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.expanded && !document.fullscreenElement)
    expandPlayer(false);
});
video.addEventListener("dblclick", (e) => {
  e.preventDefault();
  if (!$("expandPlayer").hidden) $("expandPlayer").click();
});
function videoRect() {
  return view.rect();
}
function localPointer(event) {
  const bounds = canvas.getBoundingClientRect();
  return [event.clientX - bounds.left, event.clientY - bounds.top];
}
function normalizePointer(event) {
  return view
    .sourceAt(...localPointer(event))
    .map((v) => Math.max(0, Math.min(1, v)));
}
function updatePlayback() {
  if ($("zoomPlayback").hidden) return;
  $("zoomPlay").textContent = video.paused ? "Play" : "Pause";
  const slider = $("zoomSeek"),
    duration = Number.isFinite(video.duration) ? video.duration : 0;
  slider.disabled =
    !duration || state.active || state.preparing || state.finishing;
  slider.max = duration;
  slider.value = video.currentTime;
  slider.setAttribute("aria-valuetext", timeLabel(video.currentTime));
  $("zoomTime").textContent =
    timeLabel(video.currentTime) + " / " + timeLabel(duration);
}
function updateViewControls() {
  const zoomed = view.zoom > 1;
  if (!zoomed || !state.editing) state.panTool = false;
  $("stage").classList.toggle(
    "pannable",
    zoomed && (!state.editing || state.panTool),
  );
  $("viewScale").textContent = Number(view.zoom.toFixed(2)) + "×";
  $("zoomOut").disabled = $("fitView").disabled = !zoomed;
  $("zoomIn").disabled = view.zoom >= VideoView.maxZoom;
  $("panTool").hidden = !state.editing;
  $("panTool").disabled = !zoomed;
  $("panTool").setAttribute("aria-pressed", String(!!state.panTool));
  $("panHint").hidden = !zoomed || state.editing;
  $("lineHint").hidden = !state.editing || zoomed;
  // Native video controls would also scale and slide off screen.
  video.controls = state.mode === "recording" && !zoomed;
  $("zoomPlayback").hidden =
    !zoomed || state.mode !== "recording" || $("viewTools").hidden;
  updatePlayback();
}
$("zoomPlay").onclick = () => {
  if (video.paused)
    video.play().catch(() => notice("Couldn't play this recording.", true));
  else video.pause();
};
$("zoomSeek").oninput = () => {
  if (!$("zoomSeek").disabled) video.currentTime = Number($("zoomSeek").value);
};
for (const event of ["play", "pause", "durationchange", "timeupdate", "seeked"])
  video.addEventListener(event, updatePlayback);
$("fitView").onclick = () => {
  view.fit();
  updateViewControls();
};
$("focusDoor").onclick = () => {
  view.focus(
    state.box ? DoorGuide.corners(state.box) : [state.a, state.b],
    state.mode === "recording" ? 54 : 0,
  );
  updateViewControls();
};
function changeZoom(factor, point = []) {
  const next = view.zoom * factor;
  view.zoomAt(next < 1.005 ? 1 : next, ...point);
  updateViewControls();
}
$("zoomIn").onclick = () => changeZoom(1.25);
$("zoomOut").onclick = () => changeZoom(1 / 1.25);
$("panTool").onclick = () => {
  state.panTool = !state.panTool;
  updateViewControls();
};
$("stage").addEventListener(
  "wheel",
  (event) => {
    if (
      $("viewTools").hidden ||
      state.drag ||
      (event.target !== video && event.target !== canvas)
    )
      return;
    // Leave ordinary page scrolling alone outside full screen.
    if (!event.altKey && !event.ctrlKey && !state.expanded) return;
    event.preventDefault();
    const delta =
      event.deltaY *
      (event.deltaMode === 1
        ? 16
        : event.deltaMode === 2
          ? canvas.clientHeight
          : 1);
    changeZoom(
      Math.exp(-Math.max(-180, Math.min(180, delta)) * 0.0025),
      localPointer(event),
    );
  },
  { passive: false },
);
$("viewTools").addEventListener("keydown", (event) => {
  const offset = {
    ArrowLeft: [-32, 0],
    ArrowRight: [32, 0],
    ArrowUp: [0, -32],
    ArrowDown: [0, 32],
  }[event.key];
  if (!offset || view.zoom === 1) return;
  event.preventDefault();
  const { width, height } = canvas.getBoundingClientRect();
  view.place(
    view.sourceAt(width / 2 + offset[0], height / 2 + offset[1]),
    width / 2,
    height / 2,
  );
});
function guide() {
  return {
    line_start: state.a,
    line_end: state.b,
    reverse: state.reverse,
    door_box: state.box || null,
  };
}
let guideWrites = Promise.resolve();
function saveGuide() {
  if (state.mode !== "recording" || !state.media) return;
  const media = state.media;
  const body = JSON.stringify(guide());
  media.guide = JSON.parse(body);
  guideWrites = guideWrites.then(() => api("/api/media/" + media.id + "/guide", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: true,
  })).catch((error) => notice("Doorway was not saved. " + error.message, true));
}
function applyGuide(g, persist = true) {
  if (!g) return;
  if (state.reviewing) {
    $("runNote").hidden = false;
    $("runNote").textContent = "Start a new count to use this doorway.";
  }
  state.a = g.line_start;
  state.b = g.line_end;
  state.reverse = g.reverse;
  state.box = g.door_box;
  if (persist && !state.drag) saveGuide();
}
function gate(rect) {
  ctx.save();
  ctx.translate(rect.x, rect.y);
  DoorGuide.draw(ctx, guide(), rect.w, rect.h, state.editing);
  ctx.restore();

  if (!state.editing && state.events.length) {
    const now = clock();
    TrackSmoother.crossings(
      ctx,
      [canvas.clientWidth - 72, 68],
      state.events.filter((e) => e.seconds <= now && e.seconds > now - 1.2),
    );
  }
}
function latestAt(rows, seconds) {
  let lo = 0,
    hi = rows.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (rows[mid].seconds <= seconds) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}
function boxesAt(seconds) {
  if (state.reviewing) {
    const index = latestAt(state.tracking, seconds);
    if (index < 0) return [];
    const current = state.tracking[index],
      next = state.tracking[index + 1];
    if (seconds - current.seconds > 0.8) return [];
    if (!next || next.seconds - current.seconds > 0.6) return current.boxes;
    const ratio = Math.max(
      0,
      Math.min(
        1,
        (seconds - current.seconds) / (next.seconds - current.seconds || 1),
      ),
    );
    return current.boxes.map((person) => {
      const target = next.boxes.find((b) => b.id === person.id);
      return target
        ? {
            ...person,
            anchor: [(person.box[0] + person.box[2]) / 2, person.box[3]],
            box: person.box.map((v, i) => v + (target.box[i] - v) * ratio),
          }
        : person;
    });
  }
  return motion.at(seconds);
}
function drawOverlay() {
  const dpr = devicePixelRatio || 1,
    bounds = canvas.getBoundingClientRect(),
    { width, height } = bounds;
  if (!width || !height) return;
  if (
    canvas.width !== Math.round(width * dpr) ||
    canvas.height !== Math.round(height * dpr)
  ) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  ctx.setTransform(canvas.width / width, 0, 0, canvas.height / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const rect = view.render(bounds);
  if (video.readyState < 2 || $("empty").hidden === false) return;
  gate(rect);
  if (!$("showBoxes").checked || state.editing) return;
  for (const person of boxesAt(clock())) {
    ctx.globalAlpha = person.alpha ?? 1;
    const [x1, y1, x2, y2] = person.box,
      x = rect.x + x1 * rect.w,
      y = rect.y + y1 * rect.h,
      w = (x2 - x1) * rect.w,
      h = (y2 - y1) * rect.h;
    ctx.fillStyle = "#d9e2d308";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "#0b3324aa";
    ctx.lineWidth = 3;
    ctx.strokeRect(x, y, w, h);
    ctx.strokeStyle = "#b4ffca";
    ctx.lineWidth = 1;
    ctx.strokeRect(x, y, w, h);
    ctx.strokeStyle = "#d9e2d3";
    ctx.lineWidth = 1.5;
    const l = Math.min(13, w * 0.3, h * 0.15);
    ctx.beginPath();
    for (const [px, py, sx, sy] of [
      [x, y, 1, 1],
      [x + w, y, -1, 1],
      [x, y + h, 1, -1],
      [x + w, y + h, -1, -1],
    ]) {
      ctx.moveTo(px, py + sy * l);
      ctx.lineTo(px, py);
      ctx.lineTo(px + sx * l, py);
    }
    ctx.stroke();
    ctx.font = "600 12px Arial";
    const labelY = Math.max(0, y - 18);
    const label = `${person.id + 1}`;
    ctx.fillStyle = "#0b3324dd";
    ctx.fillRect(
      x,
      labelY,
      Math.max(23, ctx.measureText(label).width + 12),
      17,
    );
    ctx.fillStyle = "#f3f0e5";
    ctx.fillText(label, x + 6, labelY + 12);
    TrackSmoother.dot(ctx, person, rect);
  }
  ctx.globalAlpha = 1;
}
function crossingRow(event, replay) {
  const li = document.createElement("li");
  li.className = event.direction;
  const arrow = document.createElement("span");
  arrow.className = "event-arrow";
  arrow.textContent = event.direction === "in" ? "↓" : "↑";
  const label = document.createElement("span");
  label.textContent = event.direction === "in" ? "In" : "Out";
  const time = document.createElement("time");
  const tenths = Math.round(event.seconds * 10);
  time.textContent = timeLabel(tenths / 10) + "." + (tenths % 10);
  if (replay) {
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute(
      "aria-label",
      "Replay " + label.textContent + " at " + time.textContent,
    );
    button.append(arrow, label, time);
    button.onclick = async () => {
      if (!state.reviewing || state.active) return;
      setEditing(false);
      video.currentTime = Math.max(
        0,
        Math.min(video.duration || Infinity, event.seconds - 2),
      );
      const bounds = $("stage").getBoundingClientRect();
      if (bounds.bottom < bounds.height * 0.75)
        $("stage").scrollIntoView({ block: "center" });
      try {
        await video.play();
      } catch (error) {
        if (error.name !== "AbortError")
          notice("Press Play to resume the recording.");
      }
    };
    li.append(button);
  } else li.append(arrow, label, time);
  return li;
}

function slideIn(row) {
  row.classList.add("arriving");
  row.onanimationend = () => row.classList.remove("arriving");
}

let lastEventView;
function renderEvents(count = state.events.length, animate = false) {
  const events = state.events;
  const replay = state.reviewing && events.length > 0;
  const same =
    lastEventView?.events === events && lastEventView.replay === replay;
  const previous = same ? lastEventView.count : 0;
  if (same && previous === count) return;
  lastEventView = { events, count, replay };
  $("eventTotal").textContent = replay ? count + " of " + events.length : count;
  const list = $("events");
  if (replay) {
    // Keep every crossing reachable and preserve focus while the playhead moves.
    if (!same) {
      list.replaceChildren();
      for (const event of events) list.append(crossingRow(event, true));
      list.scrollTop = 0;
    }
    const rows = list.children;
    if (previous) rows[previous - 1].removeAttribute("aria-current");
    for (
      let i = Math.min(previous, count);
      i < Math.max(previous, count);
      i++
    ) {
      rows[i].classList.toggle("passed", i < count);
      if (animate && same && i < count) slideIn(rows[i]);
      else rows[i].classList.remove("arriving");
    }
    if (count) rows[count - 1].setAttribute("aria-current", "time");
    // Scroll only the list, and leave it alone while someone is choosing a row.
    if (!list.matches(":hover, :focus-within")) {
      const current = rows[Math.max(0, count - 1)];
      const top = current.offsetTop;
      const bottom = top + current.offsetHeight;
      if (top < list.scrollTop) list.scrollTop = top;
      else if (bottom > list.scrollTop + list.clientHeight)
        list.scrollTop = bottom - list.clientHeight;
    }
    return;
  }
  if (!count) {
    const li = document.createElement("li");
    li.className = "quiet";
    li.textContent = "No crossings";
    list.replaceChildren(li);
    return;
  }
  const advancing = animate && same && previous < count;
  const first = Math.max(advancing ? previous : 0, count - 5);
  const rows = events
    .slice(first, count)
    .reverse()
    .map((event) => crossingRow(event, false));
  if (advancing) rows.forEach(slideIn);
  if (advancing && previous) {
    while (list.childElementCount + rows.length > 5)
      list.lastElementChild.remove();
    list.prepend(...rows);
  } else list.replaceChildren(...rows);
}
function drawTimeline() {
  const rows = state.timeline,
    duration = Math.max(10, rows.at(-1)?.seconds || clock() || 0),
    max = Math.max(1, ...rows.map((r) => r.estimated_inside), state.initial),
    min = Math.min(0, ...rows.map((r) => r.estimated_inside));
  const x = (t) => 48 + (t / duration) * 930,
    y = (v) => 152 - ((v - min) / (max - min || 1)) * 125;
  const svg = $("chart");
  svg.replaceChildren();
  const ns = "http://www.w3.org/2000/svg";
  const add = (tag, attrs, text) => {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    svg.append(el);
    return el;
  };
  for (let i = 0; i <= 4; i++) {
    const val = min + ((max - min) * i) / 4,
      yp = y(val);
    add("line", { x1: 48, x2: 978, y1: yp, y2: yp, stroke: "#17221b12" });
    if (Number.isInteger(val))
      add("text", { x: 31, y: yp + 3, "text-anchor": "end" }, val);
  }
  for (let i = 0; i <= 5; i++)
    add(
      "text",
      { x: x((duration * i) / 5), y: 184, "text-anchor": "middle" },
      timeLabel((duration * i) / 5),
    );
  if (rows.length) {
    let path = `M ${x(0)} ${y(state.initial)}`;
    let previous = state.initial;
    for (const row of rows) {
      path += ` L ${x(row.seconds)} ${y(previous)} L ${x(row.seconds)} ${y(row.estimated_inside)}`;
      previous = row.estimated_inside;
    }
    path += ` L ${x(duration)} ${y(previous)}`;
    add("path", {
      d: `${path} L ${x(duration)} ${y(0)} L ${x(0)} ${y(0)} Z`,
      fill: "#1767400d",
    });
    add("path", {
      d: path,
      fill: "none",
      stroke: "#176740",
      "stroke-width": 2.5,
      "stroke-linejoin": "round",
    });
  }
  const buckets = new Map();
  for (const event of state.events) {
    const bucket = Math.floor(event.seconds / Math.max(1, duration / 50));
    buckets.set(
      bucket,
      (buckets.get(bucket) || 0) + (event.direction === "in" ? 1 : -1),
    );
  }
  for (const [bucket, value] of buckets) {
    const t = bucket * Math.max(1, duration / 50);
    add("rect", {
      x: x(t),
      y: 158,
      width: Math.max(3, 930 / 60),
      height: Math.min(10, Math.abs(value) * 3 + 2),
      fill: "#c89578",
      rx: 1,
    });
  }
  if (state.active || state.reviewing)
    add("line", {
      x1: x(Math.min(duration, clock())),
      x2: x(Math.min(duration, clock())),
      y1: 22,
      y2: 158,
      stroke: "#0b332450",
      "stroke-dasharray": "3 4",
    });
  $("elapsed").textContent = timeLabel(clock());
}
function resetCount() {
  motion.clear();
  state.savedLive = false;
  state.lastSent = -1;
  state.initial = Math.max(0, Number($("initialInside").value) || 0);
  state.peak = state.initial;
  state.events = [];
  state.tracking = [];
  state.latest = state.previous = null;
  state.timeline = [
    { seconds: 0, inflow: 0, outflow: 0, estimated_inside: state.initial },
  ];
  state.reviewing = false;
  numbers(state.initial, 0, 0);
  renderEvents();
  drawTimeline();
  $("insideNote").textContent =
    `Started with ${state.initial} ${state.initial === 1 ? "person" : "people"} inside`;
  $("downloads").hidden = true;
}
async function useMedia(media, resetLine = true) {
  if (state.active || state.preparing) await finish(false);
  closeCamera();
  state.mode = "recording";
  state.media = media;
  state.reviewing = false;
  $("recordingTab").setAttribute("aria-selected", "true");
  $("cameraTab").setAttribute("aria-selected", "false");
  $("recordingTools").hidden = false;
  $("cameraTools").hidden = true;
  video.srcObject = null;
  video.controls = true;
  video.src = media.url;
  video.load();
  state.sourceFps = media.info.fps;
  state.displayFps = 0;
  state.frameTimes = [];
  $("empty").hidden = true;
  $("sourceTitle").textContent = media.name;
  const attr = media.attribution || {};
  $("credit").replaceChildren();
  if (attr.source) {
    const link = document.createElement("a");
    link.href = attr.source;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = attr.credit || "Video source";
    $("credit").append(
      link,
      document.createTextNode(
        ` · ${attr.license || ""} · ${media.info.width} × ${media.info.height} · ${media.info.fps.toFixed(2)} fps`,
      ),
    );
  }
  if (resetLine) {
    window.history?.replaceState(null, "", "/video?media=" + media.id);
    state.a = attr.line?.[0] || [0.2, 0.6];
    state.b = attr.line?.[1] || [0.8, 0.6];
    state.reverse = !!attr.reverse;
    state.box = null;
    applyGuide(media.guide, false);
    setEditing(false);
    if (attr.initial_inside !== undefined)
      $("initialInside").value = attr.initial_inside;
    if (attr.model) $("model").value = attr.model;
    resetCount();
  }
  $("runNote").hidden = true;
  $("runNote").textContent = "Place the line across the entrance, then start.";
  notice();
  status("Ready");
  buttons();
}
async function cameraMode() {
  if (state.active || state.preparing) await finish(false);
  closeCamera();
  if (state.mode !== "camera") {
    state.box = null;
    state.a = [0.2, 0.6];
    state.b = [0.8, 0.6];
    state.reverse = false;
    setEditing(false);
    $("runNote").hidden = true;
    window.history?.replaceState(null, "", "/video");
  }
  state.mode = "camera";
  state.reviewing = false;
  video.pause();
  video.removeAttribute("src");
  video.srcObject = null;
  video.load();
  $("recordingTab").setAttribute("aria-selected", "false");
  $("cameraTab").setAttribute("aria-selected", "true");
  $("recordingTools").hidden = true;
  $("cameraTools").hidden = false;
  $("empty").hidden = false;
  $("sourceTitle").textContent = "USB camera";
  $("credit").textContent = "";
  state.sourceFps = state.displayFps = 0;
  state.frameTimes = [];
  state.startClock = performance.now();
  resetCount();
  status("Ready");
  notice();
  $("runNote").textContent =
    "Open the camera, then place the line across the entrance.";
  stats();
  buttons();
}
function closeCamera() {
  view.fit();
  state.drag = null;
  state.cameraRequest++;
  state.cameraOpening = false;
  if (state.stream) state.stream.getTracks().forEach((track) => track.stop());
  state.stream = null;
  video.srcObject = null;
  $("closeCamera").hidden = true;
  $("openCamera").hidden = false;
}
async function openCamera() {
  closeCamera();
  const request = state.cameraRequest;
  state.cameraOpening = true;
  buttons();
  status("Opening camera");
  notice("Allow camera access in your browser.");
  try {
    if (!navigator.mediaDevices?.getUserMedia)
      throw new Error("Open this page at localhost to use a camera.");
    const device = $("cameraSelect").value;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        ...(device ? { deviceId: { exact: device } } : {}),
        width: { ideal: 1280 },
        height: { ideal: 720 },
        frameRate: { ideal: 30 },
      },
    });
    if (request !== state.cameraRequest) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    state.stream = stream;
    video.srcObject = state.stream;
    video.controls = false;
    await video.play();
    state.sourceFps =
      state.stream.getVideoTracks()[0].getSettings().frameRate || 30;
    const devices = (await navigator.mediaDevices.enumerateDevices()).filter(
      (d) => d.kind === "videoinput",
    );
    $("cameraSelect").replaceChildren();
    for (const [i, d] of devices.entries()) {
      const option = document.createElement("option");
      option.value = d.deviceId;
      option.textContent = d.label || `Camera ${i + 1}`;
      $("cameraSelect").append(option);
    }
    if (device) $("cameraSelect").value = device;
    const chosen = state.stream.getVideoTracks()[0];
    chosen.addEventListener("ended", () => {
      finish(false);
      closeCamera();
      notice(
        "The camera disconnected. Plug it back in, then open it again.",
        true,
      );
      $("empty").hidden = false;
      buttons();
    });
    $("empty").hidden = true;
    $("closeCamera").hidden = false;
    $("openCamera").hidden = true;
    notice();
    status("Camera open");
    $("sourceTitle").textContent = chosen.label || "USB camera";
    state.startClock = performance.now();
    state.a = [0.2, 0.6];
    state.b = [0.8, 0.6];
    resetCount();
    buttons();
  } catch (error) {
    if (request !== state.cameraRequest) return;
    closeCamera();
    const messages = {
      NotFoundError: "No camera found. Plug in the USB webcam, then try again.",
      NotAllowedError:
        "Camera access is off. Allow this page to use the camera, then try again.",
      NotReadableError:
        "The camera is busy. Close it in other apps, then try again.",
    };
    notice(messages[error.name] || error.message, true);
    status("Camera unavailable");
    buttons();
  } finally {
    if (request === state.cameraRequest) {
      state.cameraOpening = false;
      buttons();
    }
  }
}
function setEditing(value) {
  state.editing = value;
  state.panTool = false;
  state.drag = null;
  $("stage").classList.toggle("editing", value);
  updateViewControls();
  $("boxButton").setAttribute("aria-pressed", String(!!state.box));
  $("lineHint").textContent = DoorGuide.hint(guide());
  $("lineButton").textContent = value
    ? "Done"
    : state.box
      ? "Edit box"
      : "Place line";
}
$("boxButton").onclick = () => {
  const { w, h } = videoRect();
  applyGuide(DoorGuide.toggle(guide(), w, h));
  setEditing(true);
};
canvas.addEventListener("pointerdown", (event) => {
  if (state.drag || event.button > 1) return;
  const pan =
    view.zoom > 1 &&
    (!state.editing || state.panTool || event.altKey || event.button === 1);
  if (!pan && (!state.editing || event.button !== 0)) return;
  event.preventDefault();
  const { w, h } = videoRect();
  state.drag = pan
    ? { id: event.pointerId, pan: view.sourceAt(...localPointer(event)) }
    : {
        id: event.pointerId,
        handle: DoorGuide.pick(guide(), normalizePointer(event), w, h),
      };
  $("stage").classList.toggle("panning", pan);
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (state.drag?.id !== event.pointerId) return;
  if (state.drag.pan) {
    view.place(state.drag.pan, ...localPointer(event));
    return;
  }
  const { w, h } = videoRect();
  applyGuide(DoorGuide.move(state.drag.handle, normalizePointer(event), w, h));
});
canvas.addEventListener("lostpointercapture", () => {
  if (state.drag && !state.drag.pan) saveGuide();
  state.drag = null;
  $("stage").classList.remove("panning");
});
function framePacket(blob, seconds, index) {
  return blob.arrayBuffer().then((jpeg) => {
    const bytes = new Uint8Array(12 + jpeg.byteLength),
      view = new DataView(bytes.buffer);
    view.setFloat64(0, seconds, true);
    view.setUint32(8, index, true);
    bytes.set(new Uint8Array(jpeg), 12);
    return bytes;
  });
}
function sampleFrame() {
  if (
    !state.active ||
    state.inFlight ||
    state.finishing ||
    video.readyState < 2 ||
    (state.mode === "recording" && video.paused)
  )
    return;
  const seconds = clock(),
    target = Number($("targetFps").value);
  if (seconds - state.lastSent < 1 / target - 0.003) return;
  state.lastSent = seconds;
  state.inFlight = true;
  const sequence = state.sequence++,
    socket = state.socket;
  if (state.mode === "recording" && state.media?.info?.fps > 0) {
    socket.send(JSON.stringify({ type: "playhead", seconds }));
    return;
  }
  captureCtx.drawImage(video, 0, 0, capture.width, capture.height);
  capture.toBlob(
    async (blob) => {
      try {
        if (!blob) throw new Error("Could not read the video frame.");
        const packet = await framePacket(blob, seconds, sequence);
        if (
          (state.active || state.finishing) &&
          socket === state.socket &&
          socket.readyState === WebSocket.OPEN
        )
          socket.send(packet);
        else state.inFlight = false;
      } catch (error) {
        state.inFlight = false;
        notice(error.message, true);
        finish(false);
      } finally {
        if (state.finishing && !state.inFlight) sendFinish();
      }
    },
    "image/jpeg",
    0.82,
  );
}
let lastStatsUpdate = -Infinity;
function stats(throttle = false) {
  const now = performance.now();
  if (throttle && now - lastStatsUpdate < 1000) return;
  lastStatsUpdate = now;
  const source =
    state.displayFps > 0 && !video.paused
      ? `${state.displayFps.toFixed(1)} fps display`
      : state.sourceFps
        ? `${state.sourceFps.toFixed(0)} fps video`
        : "";
  const lag =
    state.mode === "recording" && state.latest
      ? clock() - state.latest.seconds
      : 0;
  const value = state.active
    ? `${source} · ${state.trackingFps.toFixed(1)} fps tracking · ${lag > 0.55 ? lag.toFixed(1) + " s behind" : (state.latest?.inference_ms || 0) + " ms"}`
    : (state.mode === "recording" ? state.media : state.stream)
      ? `${source} · ${state.reviewing ? "saved tracking" : "native playback"}`
      : "No video open";
  if ($("frameStats").textContent !== value) {
    $("frameStats").textContent = value;
    $("frameStats").title = value;
  }
}
async function startCount() {
  const initial = Number($("initialInside").value);
  if (!Number.isInteger(initial) || initial < 0) {
    notice("Enter a whole starting count of zero or more.", true);
    return;
  }
  if (Math.hypot(state.a[0] - state.b[0], state.a[1] - state.b[1]) < 0.02) {
    notice("Move the line endpoints farther apart.", true);
    return;
  }
  setEditing(false);
  resetCount();
  notice();
  state.preparing = true;
  state.finishing = false;
  state.finishSent = false;
  state.finishPromise = null;
  state.inFlight = false;
  state.lastSent = -1;
  state.sequence = 0;
  state.resultTimes = [];
  buttons();
  status("Loading model");
  $("runNote").hidden = true;
  $("runNote").textContent = "The video will play when tracking is ready.";
  if (state.mode === "recording") {
    video.pause();
    state.internalSeek = true;
    if (video.currentTime > 0.01) {
      await new Promise((resolve) => {
        video.addEventListener("seeked", resolve, { once: true });
        video.currentTime = 0;
      });
    }
  }
  const scale = Math.min(1, 960 / video.videoWidth, 720 / video.videoHeight);
  capture.width = Math.round(video.videoWidth * scale);
  capture.height = Math.round(video.videoHeight * scale);
  const socket = new WebSocket(
    `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/count`,
  );
  state.socket = socket;
  socket.onopen = () =>
    socket.send(
      JSON.stringify({
        mode: state.mode,
        media_id: state.media?.id,
        name: $("sessionName").value,
        width: capture.width,
        height: capture.height,
        fps: Number($("targetFps").value),
        native_frames: state.mode === "recording" && state.media?.info?.fps > 0,
        source_fps: state.sourceFps,
        device: $("device").value,
        config: {
          door_box: state.box || null,
          line_start: state.a,
          line_end: state.b,
          reverse: state.reverse,
          initial_inside: initial,
          model: $("model").value,
          tracker: $("tracker").value,
          lost_seconds: 3,
          appearance: $("tracker").value === "botsort",
          crossing_margin: Number($("margin").value),
        },
      }),
    );
  socket.onmessage = async (event) => {
    const data = JSON.parse(event.data);
    if (data.type === "loading") {
      status("Loading model");
      return;
    }
    if (data.type === "ready") {
      state.sessionId = data.session_id;
      state.preparing = false;
      state.active = true;
      state.startClock = performance.now();
      state.internalSeek = false;
      buttons();
      status("Counting", true);
      $("runNote").textContent =
        data.provider === "CPUExecutionProvider"
          ? "Counting on the CPU"
          : "GPU tracking is on";
      $("timelineCaption").textContent =
        "Move over the timeline to read the count at any point.";
      await video.play().catch(() => {});
      return;
    }
    if (data.type === "caught_up") {
      state.inFlight = false;
      if (state.finishing) sendFinish();
      return;
    }
    if (data.type === "frame") {
      if (!data.native) state.inFlight = false;
      state.previous = state.latest;
      state.latest = data;
      motion.update(data.boxes, data.seconds);
      state.tracking.push(data);
      state.events.push(...data.events);
      numbers(data.inside, data.inflow, data.outflow);
      const last = state.timeline.at(-1);
      if (last.inflow !== data.inflow || last.outflow !== data.outflow)
        state.timeline.push({
          seconds: data.seconds,
          inflow: data.inflow,
          outflow: data.outflow,
          estimated_inside: data.inside,
        });
      const now = performance.now();
      state.resultTimes.push(now);
      state.resultTimes = state.resultTimes.filter((t) => now - t < 2000);
      state.trackingFps =
        state.resultTimes.length > 1
          ? (state.resultTimes.length - 1) /
            ((now - state.resultTimes[0]) / 1000)
          : 0;
      if (data.events.length) renderEvents(state.events.length, true);
      stats(true);
      if (state.finishing && !data.native) sendFinish();
      return;
    }
    if (data.type === "finished") {
      const id = data.session_id;
      state.active = state.preparing = false;
      socket.expectedClose = true;
      socket.close();
      try {
        await loadSession(id, false);
        toast("Saved");
      } catch (error) {
        notice(error.message, true);
      } finally {
        state.finishing = false;
        state.finishResolve?.();
        state.finishResolve = null;
        buttons();
      }
      return;
    }
    if (data.type === "error") {
      const downloadFailed = state.preparing && /urlopen error|getaddrinfo failed/i.test(data.message);
      notice(downloadFailed
        ? "Counting could not start. TrafTrac could not download the person detector. Check your internet connection and select Start counting again."
        : data.message, true);
      if (state.preparing && !video.srcObject) video.pause();
      state.active = state.preparing = state.finishing = false;
      state.inFlight = false;
      buttons();
      status("Stopped");
      socket.expectedClose = true;
      socket.close();
      state.finishResolve?.();
      state.finishResolve = null;
    }
  };
  socket.onerror = () => {
    notice(
      "The tracking connection stopped. Check that Traftrac is still running.",
      true,
    );
  };
  socket.onclose = () => {
    if (socket !== state.socket || socket.expectedClose) return;
    if (state.active || state.preparing || state.finishing) {
      state.active = state.preparing = state.finishing = false;
      state.inFlight = false;
      status("Connection closed");
      notice(
        "The count stopped when the connection closed. Recorded crossings are kept in Past counts.",
      );
      state.finishResolve?.();
      state.finishResolve = null;
      buttons();
    }
  };
}
function sendFinish() {
  if (!state.finishSent && state.socket?.readyState === WebSocket.OPEN) {
    state.finishSent = true;
    state.socket.send(
      JSON.stringify({ type: "finish", complete: state.completed }),
    );
  }
}
async function finish(complete = false) {
  if (state.preparing) {
    if (state.socket) {
      state.socket.expectedClose = true;
      state.socket.close();
    }
    state.preparing = false;
    state.active = false;
    status("Ready");
    buttons();
    return;
  }
  if (state.finishing) return state.finishPromise;
  if (!state.active) return;
  state.finishPromise = new Promise(
    (resolve) => (state.finishResolve = resolve),
  );
  state.completed = complete;
  state.active = false;
  state.finishing = true;
  buttons();
  status("Saving the count");
  if (state.mode === "recording") video.pause();
  if (!state.inFlight) sendFinish();
  return state.finishPromise;
}
async function loadSession(id, changeSource = true) {
  const data = await api(`/api/sessions/${id}`);
  if (changeSource) {
    closeCamera();
    if (data.source) await useMedia(data.source, false);
    else {
      video.pause();
      video.removeAttribute("src");
      video.load();
      $("empty").hidden = false;
      $("sourceTitle").textContent = data.summary.source_name;
    }
  }
  state.sessionId = id;
  state.reviewing = !!data.source;
  state.savedLive = !data.source;
  state.savedDuration = data.summary.duration_seconds;
  state.tracking = data.tracking;
  state.events = data.events;
  state.timeline = data.timeline;
  state.initial = data.summary.starting_inside;
  state.peak = data.summary.peak_inside;
  const config = data.summary.configuration;
  state.a = config.line_start;
  state.b = config.line_end;
  state.reverse = config.reverse;
  for (const [id, value] of Object.entries({
    model: config.model,
    tracker: config.tracker,
    margin: config.crossing_margin,
  })) {
    if (Array.from($(id).options || []).some((o) => o.value === String(value)))
      $(id).value = String(value);
  }
  if (data.metadata?.target_fps) {
    $("targetFps").value = data.metadata.target_fps;
    $("targetFps").oninput();
  }
  state.box = config.door_box || null;
  setEditing(false);
  $("sessionName").value = data.summary.name;
  $("initialInside").value = state.initial;
  numbers(
    data.summary.estimated_inside,
    data.summary.inflow,
    data.summary.outflow,
  );
  setNumber("peak", state.peak);
  if (!data.source || !changeSource) renderEvents();
  drawTimeline();
  $("insideNote").textContent =
    `Started with ${state.initial} ${state.initial === 1 ? "person" : "people"} inside`;
  $("downloads").hidden = false;
  $("csvDownload").href = `/api/sessions/${id}/export/timeline.csv`;
  $("reportDownload").href = `/api/sessions/${id}/export/report.html`;
  window.history?.replaceState(null, "", "/video?session=" + id);
  $("runNote").hidden = !data.source || !!state.events.length;
  $("runNote").textContent = data.source
    ? state.events.length
      ? "Play to review."
      : "No crossings recorded. Set the threshold where feet cross the doorway. For a distant entrance, try Door box and a narrow buffer."
    : "Live video wasn’t saved. The count and timeline are here.";
  $("timelineCaption").textContent =
    data.summary.status === "complete"
      ? "Saved count · hover over the timeline, or replay the video."
      : `Saved ${data.summary.status} count · covers the frames that were processed.`;
  if (data.summary.negative_occupancy_detected)
    notice(
      "This estimate went below zero. Check the starting count, the line, and the review video.",
    );
  else notice();
  if (data.source && changeSource) {
    state.internalSeek = true;
    video.currentTime = 0;
    state.internalSeek = false;
    syncReplay();
  }
  status("Saved count");
  stats();
  buttons();
}
async function showHistory() {
  $("historyDialog").showModal();
  $("historyList").textContent = "Loading…";
  try {
    const rows = await api("/api/sessions");
    $("historyList").replaceChildren();
    if (!rows.length) $("historyList").textContent = "No saved counts";
    for (const row of rows) {
      const button = document.createElement("button");
      button.className = "history-row";
      const text = document.createElement("span"),
        title = document.createElement("strong"),
        detail = document.createElement("small");
      title.textContent = row.name;
      detail.textContent = `${row.inflow} in · ${row.outflow} out · ${row.estimated_inside} inside · ${row.status}`;
      text.append(title, detail);
      button.append(text, document.createTextNode("↗"));
      button.onclick = async () => {
        try {
          await finish(false);
          await loadSession(row.session_id);
          $("historyDialog").close();
        } catch (e) {
          notice(e.message, true);
        }
      };
      $("historyList").append(button);
    }
  } catch (e) {
    $("historyList").textContent = e.message;
  }
}
async function showSamples() {
  $("samplesDialog").showModal();
  $("sampleList").textContent = "Loading…";
  try {
    const data = await api("/api/info");
    $("sampleList").replaceChildren();
    for (const sample of data.samples) {
      const button = document.createElement("button");
      button.className = "sample-row";
      const text = document.createElement("span"),
        title = document.createElement("strong"),
        detail = document.createElement("small");
      title.textContent = sample.name;
      detail.textContent = sample.description;
      text.append(title, detail);
      button.append(text, document.createTextNode("↗"));
      button.onclick = async () => {
        button.disabled = true;
        detail.textContent = "Opening the video…";
        try {
          const media = await api(`/api/samples/${sample.key}`, {
            method: "POST",
          });
          await useMedia(media);
          if (media.info.use_frame_clock) $("margin").value = "0.015";
          $("samplesDialog").close();
        } catch (e) {
          detail.textContent = e.message;
          button.disabled = false;
        }
      };
      $("sampleList").append(button);
    }
  } catch (e) {
    $("sampleList").textContent = e.message;
  }
}
function importProgress(label, done, total) {
  if ($("importLabel").textContent !== label) {
    $("importLabel").textContent = label;
    status(label);
  }
  if (total > 0) {
    const percent = Math.min(100, Math.floor((100 * done) / total));
    $("importBar").value = percent;
    $("importPercent").textContent = percent + "%";
  } else {
    $("importBar").removeAttribute("value");
    $("importPercent").textContent = "";
  }
}
function requestRecording(file, path) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(
      "POST",
      "/api/media/" + (file ? "upload" : "local") + "?progress=true",
    );
    if (file) {
      xhr.upload.onprogress = (e) =>
        importProgress(
          "Uploading video",
          e.loaded,
          e.lengthComputable ? e.total : 0,
        );
      xhr.upload.onload = () => importProgress("Preparing playback");
    }
    let offset = 0,
      media = null;
    function consume() {
      const body = xhr.responseText;
      let end;
      while ((end = body.indexOf("\n", offset)) !== -1) {
        const item = JSON.parse(body.slice(offset, end));
        offset = end + 1;
        if (item.error) throw Error(item.error);
        if (item.phase === "convert")
          importProgress("Converting for playback", item.done, item.total);
        if (item.media) media = item.media;
      }
    }
    xhr.onprogress = () => {
      try {
        consume();
      } catch (e) {
        reject(e);
        xhr.abort();
      }
    };
    xhr.onerror = xhr.onabort = () =>
      reject(Error("Lost connection to Traftrac. Try again."));
    xhr.onload = () => {
      try {
        if (xhr.status !== 200)
          throw Error(
            JSON.parse(xhr.responseText).detail || "Could not open this file.",
          );
        consume();
        if (!media && !offset) media = JSON.parse(xhr.responseText);
        if (!media?.url)
          throw Error("Video preparation was interrupted. Try again.");
        resolve(media);
      } catch (e) {
        reject(e);
      }
    };
    if (file) {
      const form = new FormData();
      form.append("file", file);
      xhr.send(form);
    } else {
      xhr.setRequestHeader("Content-Type", "application/json");
      xhr.send(JSON.stringify({ path }));
    }
  });
}
async function openRecording(file, path, existing = null) {
  await guideWrites;
  if (state.importing) return;
  state.importing = true;
  buttons();
  notice();
  $("importPanel").hidden = false;
  $("importLabel").textContent = "";
  $("importName").textContent = file?.name || path?.split(/[\\/]/).at(-1) || "";
  importProgress(
    file ? "Uploading video" : "Preparing playback",
    0,
    file?.size,
  );
  try {
    if (file?.size > 2 * 1024 ** 3) throw Error("Over 2 GB. Use File path.");
    const media = existing
      ? await api("/api/media/" + existing)
      : await requestRecording(file, path);
    await useMedia(media);
    importProgress("Opening video");
    if (video.readyState < 2)
      await new Promise((resolve, reject) => {
        const clear = () => {
          clearTimeout(timer);
          video.removeEventListener("loadeddata", ready);
          video.removeEventListener("error", fail);
        };
        const ready = () => {
          clear();
          resolve();
        };
        const fail = () => {
          clear();
          reject(Error("Could not play this recording. Try an H.264 MP4."));
        };
        const timer = setTimeout(fail, 45000);
        video.addEventListener("loadeddata", ready);
        video.addEventListener("error", fail);
        if (video.error) fail();
      });
    status("Ready");
  } catch (e) {
    notice(e.message, true);
    status("Video not open");
  } finally {
    state.importing = false;
    $("importPanel").hidden = true;
    $("fileInput").value = "";
    buttons();
  }
}
$("fileInput").addEventListener("change", (event) => {
  const file = event.target.files[0];
  if (file) openRecording(file);
});
$("pathButton").onclick = () => {
  const path = prompt("Path to the recording on this computer");
  if (path?.trim()) openRecording(null, path);
};
$("sampleButton").onclick = showSamples;
$("cameraTab").onclick = cameraMode;
$("recordingTab").onclick = async () => {
  if (state.active || state.preparing) await finish(false);
  closeCamera();
  state.mode = "recording";
  if (state.media) await useMedia(state.media);
  else {
    $("recordingTab").setAttribute("aria-selected", "true");
    $("cameraTab").setAttribute("aria-selected", "false");
    $("recordingTools").hidden = false;
    $("cameraTools").hidden = true;
    $("empty").hidden = false;
    buttons();
  }
};
$("openCamera").onclick = openCamera;
$("cameraSelect").onchange = () => {
  if (state.stream && !state.active && !state.preparing) openCamera();
};
$("closeCamera").onclick = async () => {
  await finish(false);
  closeCamera();
  $("empty").hidden = false;
  $("sourceTitle").textContent = "USB camera";
  buttons();
  status("Camera closed");
};
$("startButton").onclick = startCount;
$("stopButton").onclick = () => finish(false);
$("lineButton").onclick = () => setEditing(!state.editing);
$("flipButton").onclick = () =>
  applyGuide({ ...guide(), reverse: !state.reverse });
$("settingsButton").onclick = () => {
  if (state.active || state.preparing) {
    toast("Finish this count before changing its settings.");
    return;
  }
  $("settingsDialog").showModal();
};
$("targetFps").oninput = () => {
  $("fpsLabel").textContent = `${$("targetFps").value} fps`;
};
$("historyNav").onclick = () => {
  location.href = "/reports";
};
$("closeHistory").onclick = () => $("historyDialog").close();
$("closeSamples").onclick = () => $("samplesDialog").close();
$("watchNav").onclick = () => $("historyDialog").close();
$("initialInside").oninput = () => {
  if (!state.active && !state.reviewing) {
    state.initial = Number($("initialInside").value) || 0;
    state.peak = state.initial;
    numbers(state.initial, 0, 0);
    drawTimeline();
    $("insideNote").textContent = `Starting with ${state.initial} inside`;
  }
};
video.addEventListener("loadeddata", () => {
  buttons();
  stats();
});
video.addEventListener("ended", () => {
  if (state.active) finish(true);
});
let replaySeeking = false;
video.addEventListener("emptied", () => {
  replaySeeking = false;
});
video.addEventListener("seeking", () => {
  replaySeeking = true;
  if (state.active && !state.internalSeek) {
    finish(false);
    notice(
      "Playback moved. This count was saved; start a new count from the beginning to count the whole recording.",
    );
  }
});
video.addEventListener("pause", () => {
  stats();
  if (state.active && state.mode === "recording") status("Paused");
});
video.addEventListener("play", () => {
  stats();
  if (state.active) status("Counting", true);
});
function syncReplay() {
  if (!state.reviewing) return;
  const seconds = clock();
  const index = latestAt(state.timeline, seconds);
  if (index >= 0) {
    const row = state.timeline[index];
    if (
      row.estimated_inside !== state.inside ||
      row.inflow !== state.inflow ||
      row.outflow !== state.outflow
    )
      numbers(row.estimated_inside, row.inflow, row.outflow);
  }
  renderEvents(
    latestAt(state.events, seconds) + 1,
    !video.paused && !video.seeking && !replaySeeking,
  );
}
video.addEventListener("seeked", () => {
  syncReplay();
  replaySeeking = false;
});
video.addEventListener("timeupdate", syncReplay);
video.addEventListener("error", () => {
  if (video.getAttribute("src"))
    notice(
      "This video could not play in the browser. Try an H.264 MP4 recording.",
      true,
    );
});
// Keep native recording analysis within the overlay's 550 ms lifetime.
// A zero rate holds the playhead without changing the user's pause state.
let requestedRate = null, pacedRate = null;
function paceRecording() {
  if (!state.active || state.finishing || state.mode !== "recording" ||
      !state.media?.info?.fps || !$("showBoxes").checked) {
    if (pacedRate !== null && video.playbackRate === pacedRate)
      video.playbackRate = requestedRate;
    requestedRate = pacedRate = null;
    return;
  }
  if (pacedRate === null || video.playbackRate !== pacedRate)
    requestedRate = video.playbackRate;
  const lag = clock() - (state.latest?.seconds ?? 0);
  const rate = lag > 0.38 && state.inFlight ? 0
    : lag > 0.20 ? Math.min(requestedRate, 0.5) : requestedRate;
  if (video.playbackRate !== rate) {
    try { video.playbackRate = rate; }
    catch { video.playbackRate = Math.min(requestedRate, 0.5); }
  }
  pacedRate = video.playbackRate;
}
function animation(now) {
  paceRecording();
  drawOverlay();
  sampleFrame();
  if (state.reviewing && !video.paused) syncReplay();
  if (now - state.lastChart > 250) {
    drawTimeline();
    state.lastChart = now;
  }
  requestAnimationFrame(animation);
}
if (video.requestVideoFrameCallback) {
  const frameLoop = (now, metadata) => {
    if (metadata.presentedFrames < (state.frameTimes.at(-1)?.frames || 0))
      state.frameTimes = [];
    state.frameTimes.push({ now, frames: metadata.presentedFrames });
    state.frameTimes = state.frameTimes.filter((t) => now - t.now < 2000);
    state.displayFps =
      state.frameTimes.length > 1
        ? (metadata.presentedFrames - state.frameTimes[0].frames) /
          ((now - state.frameTimes[0].now) / 1000)
        : 0;
    if (!state.active) stats(true);
    video.requestVideoFrameCallback(frameLoop);
  };
  video.requestVideoFrameCallback(frameLoop);
}
const heartbeat = setInterval(() => {
  if (state.socket?.readyState === WebSocket.OPEN)
    state.socket.send(JSON.stringify({ type: "ping" }));
}, 30000);
window.addEventListener("pagehide", () => {
  clearInterval(heartbeat);
  closeCamera();
  state.socket?.close();
});
$("chart").addEventListener("pointermove", (event) => {
  const rect = $("chart").getBoundingClientRect(),
    x = ((event.clientX - rect.left) / rect.width) * 1000,
    duration = Math.max(10, state.timeline.at(-1)?.seconds || 0),
    seconds = Math.max(0, Math.min(duration, ((x - 48) / 930) * duration)),
    index = latestAt(state.timeline, seconds),
    row = state.timeline[Math.max(0, index)];
  if (!row) return;
  const tip = $("chartTip");
  tip.textContent = `${timeLabel(seconds)} · ${row.estimated_inside} inside · ${row.inflow} in · ${row.outflow} out`;
  tip.hidden = false;
  tip.style.left = `${Math.min(rect.width - 270, Math.max(0, event.clientX - rect.left))}px`;
});
$("chart").addEventListener(
  "pointerleave",
  () => ($("chartTip").hidden = true),
);
resetCount();
requestAnimationFrame(animation);
const requestedSession = new URLSearchParams(location.search).get("session");
if (requestedSession && /^[a-f0-9]{32}$/.test(requestedSession))
  loadSession(requestedSession).catch((error) => notice(error.message, true));
else {
  const savedMedia = new URLSearchParams(location.search).get("media");
  if (savedMedia && /^[a-f0-9]{32}$/.test(savedMedia))
    openRecording(null, null, savedMedia);
}
