const $ = (id) => document.getElementById(id);
let config,
  latest = {},
  cameraEdit = null,
  doorEdit = null,
  calibration = null,
  socket,
  retry,
  drawingFrame = 0;
const views = new Map();
let display;
try { display = Dashboard.preferences(JSON.parse(localStorage.getItem("traftrac.dashboard") || "null")); }
catch { display = Dashboard.preferences(null); }
function saveDisplay() {
  try { localStorage.setItem("traftrac.dashboard", JSON.stringify(display)); } catch {}
  applyDisplay();
}
function applyDisplay() {
  document.body.classList.toggle("operator-mode", display.operator);
  $("operatorMode").setAttribute("aria-pressed", String(display.operator));
  $("operatorMode").textContent = display.operator ? "Exit operator mode" : "Operator mode";
  $("showLabels").checked = display.labels;
  $("leaveFocus").hidden = !display.focused;
  $("cameras").classList.toggle("has-focus", !!display.focused);
  for (const item of Dashboard.ordered(config?.cameras || [], display.order)) {
    const view = views.get(item.id);
    if (!view) continue;
    $("cameras").append(view.card);
    view.card.hidden = !!display.focused && display.focused !== item.id;
    view.focus.textContent = display.focused === item.id ? "All cameras" : "Focus";
    view.focus.setAttribute("aria-pressed", String(display.focused === item.id));
  }
}
function moveView(cameraId, delta) {
  const list = Dashboard.ordered(config.cameras, display.order).map(c => c.id);
  const index = list.indexOf(cameraId), target = index + delta;
  if (index < 0 || target < 0 || target >= list.length) return;
  [list[index], list[target]] = [list[target], list[index]];
  display.order = list; saveDisplay();
}
const clone = (value) => structuredClone(value);
const id = (prefix) => `${prefix}_${crypto.randomUUID().slice(0, 8)}`;
const timeLabel = (s) =>
  `${Math.floor(Math.max(0, s) / 60)
    .toString()
    .padStart(2, "0")}:${Math.floor(Math.max(0, s) % 60)
    .toString()
    .padStart(2, "0")}`;
async function api(path, body, method = "POST") {
  const response = await fetch(
    path,
    body === undefined
      ? {}
      : {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Request failed.");
  return data;
}
function notice(text = "", error = false) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
  $("notice").classList.toggle("error", error);
}
function formError(id, error) {
  $(id).textContent = error?.message || "";
  $(id).hidden = !error;
}
function element(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function defaultDoor(name = "Main entrance") {
  return {
    id: id("door"),
    name,
    mode: "primary",
    primary_camera: "",
    width: 3,
    depth: 3,
    line_start: [0.1, 0.5],
    line_end: [0.9, 0.5],
    reverse: false,
    merge_distance: 0.45,
    max_skew: 0.2,
  };
}
async function saveConfig(draft) {
  config = await api("/api/site/config", draft, "PUT");
  renderConfig();
  notice();
}
function drawGate(ctx, a, b, reverse, w, h) {
  const A = [a[0] * w, a[1] * h],
    B = [b[0] * w, b[1] * h];
  ctx.strokeStyle = "#dceab8";
  ctx.fillStyle = "#dceab8";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(...A);
  ctx.lineTo(...B);
  ctx.stroke();
  const dx = B[0] - A[0],
    dy = B[1] - A[1],
    length = Math.hypot(dx, dy) || 1,
    sign = reverse ? -1 : 1,
    n = [(sign * dy) / length, (-sign * dx) / length],
    m = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2],
    t = [m[0] + n[0] * 24, m[1] + n[1] * 24];
  ctx.beginPath();
  ctx.moveTo(...m);
  ctx.lineTo(...t);
  ctx.lineTo(t[0] - n[0] * 6 + n[1] * 4, t[1] - n[1] * 6 - n[0] * 4);
  ctx.moveTo(...t);
  ctx.lineTo(t[0] - n[0] * 6 - n[1] * 4, t[1] - n[1] * 6 + n[0] * 4);
  ctx.stroke();
  for (const [i, p] of [A, B].entries()) {
    ctx.beginPath();
    ctx.arc(...p, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = "12px Arial";
    ctx.fillText(i ? "B" : "A", p[0] + 8, p[1] - 7);
  }
}
function imageRect(width, height, sourceWidth, sourceHeight) {
  const scale = Math.min(width / sourceWidth, height / sourceHeight),
    w = sourceWidth * scale,
    h = sourceHeight * scale;
  return { x: (width - w) / 2, y: (height - h) / 2, w, h };
}

function renderConfig() {
  for (const view of views.values()) view.image.removeAttribute("src");
  views.clear();
  $("cameras").replaceChildren();
  $("doors").replaceChildren();
  $("emptyCameras").hidden = !!config.cameras.length;
  for (const door of config.doors) {
    const card = element("article", "door-card"),
      header = element("header"),
      name = element("h3", "", door.name),
      edit = element("button", "text-button", "Edit");
    edit.onclick = () => openDoor(door);
    header.append(name, edit);
    const counts = element("p");
    counts.id = `door_counts_${door.id}`;
    const mode = element(
      "p",
      "",
      door.mode === "fused" ? "Combined views" : "One counting view",
    );
    const floor = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    floor.setAttribute("viewBox", "0 0 200 130");
    floor.id = `door_floor_${door.id}`;
    if (door.mode !== "fused") floor.setAttribute("hidden", "");
    card.append(header, counts, mode, floor);
    $("doors").append(card);
  }
  for (const camera of config.cameras) {
    const card = element("article", "camera-card"),
      header = element("header"),
      label = element("div"),
      name = element("h3", "", camera.name),
      door = config.doors.find((d) => d.id === camera.door_id);
    label.append(name, element("small", "", door?.name || ""));
    const tools = element("div", "camera-tools"),
      cal = element("button", "button small secondary", "Calibrate"),
      edit = element("button", "button small secondary", "Edit"),
      focus = element("button", "button small secondary", "Focus"),
      previous = element("button", "text-button reorder", "←"),
      next = element("button", "text-button reorder", "→");
    previous.setAttribute("aria-label", `Move ${camera.name} earlier`);
    next.setAttribute("aria-label", `Move ${camera.name} later`);
    previous.onclick = () => moveView(camera.id, -1);
    next.onclick = () => moveView(camera.id, 1);
    focus.setAttribute("aria-label", `Focus ${camera.name}`);
    focus.onclick = () => { display.focused = display.focused === camera.id ? null : camera.id; saveDisplay(); };
    cal.onclick = () => openCalibration(camera);
    edit.onclick = () => openCamera(camera);
    cal.classList.add("setup-control"); edit.classList.add("setup-control");
    tools.append(previous, next, focus, cal, edit);
    header.append(label, tools);
    const picture = element("div", "camera-picture"),
      image = element("img"),
      canvas = element("canvas"),
      offline = element("div", "camera-offline", "Disconnected");
    image.alt = camera.name;
    picture.append(image, canvas, offline);
    const footer = element("div", "camera-meta"),
      status = element("span", "camera-status", "Disconnected"),
      stats = element("span", "", camera.enabled ? "" : "Disabled");
    footer.append(status, stats);
    card.append(header, picture, footer);
    $("cameras").append(card);
    views.set(camera.id, {
      camera,
      card,
      focus,
      image,
      canvas,
      offline,
      status,
      stats,
      cal,
      edit,
      motion: new TrackSmoother(),
      sequence: -1,
      offset: 0,
      source: null,
    });
  }
  if (!config.cameras.some(c => c.id === display.focused)) display.focused = null;
  applyDisplay();
  if (latest.cameras) applyState(latest);
}
function drawFloor(svg, door, points) {
  svg.replaceChildren();
  const ns = "http://www.w3.org/2000/svg",
    add = (tag, attrs) => {
      const el = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
      svg.append(el);
      return el;
    };
  add("rect", { x: 8, y: 8, width: 184, height: 114, rx: 6, fill: "#d9e2d3" });
  add("line", {
    x1: 8 + door.line_start[0] * 184,
    y1: 8 + door.line_start[1] * 114,
    x2: 8 + door.line_end[0] * 184,
    y2: 8 + door.line_end[1] * 114,
    stroke: "#176740",
    "stroke-width": 2,
  });
  for (const point of points || []) {
    add("circle", {
      cx: 8 + point.point[0] * 184,
      cy: 8 + point.point[1] * 114,
      r: 4,
      fill: "#176740",
    });
  }
}
let lastEvents = "",
  lastChart = 0;
function applyState(data) {
  latest = data;
  const clockOffset = performance.now()/1000 - data.server_time;
  for (const [key, value] of Object.entries({
    inside: data.inside,
    inflow: data.inflow,
    outflow: data.outflow,
  }))
    $(key).textContent = value ?? 0;
  const online = data.cameras.filter((c) => c.status === "online").length;
  const enabled = config.cameras.filter((c) => c.enabled);
  const playbackEnded = enabled.length > 0 && enabled.every((c) =>
    c.kind === "recording" && data.cameras.some((v) => v.id === c.id && v.status === "ended"));
  $("connection").textContent = data.running
    ? playbackEnded ? "Playback finished" : `${online}/${enabled.length} online`
    : "Disconnected";
  $("connection").classList.toggle("running", data.counting);
  $("adjustCount").disabled = !data.counting;
  $("adjustmentNote").hidden = !data.adjustment;
  $("adjustmentNote").textContent = `Corrections: ${data.adjustment > 0 ? "+" : ""}${data.adjustment || 0}`;
  if (data.counting && data.name) { $("countName").value = data.name; $("baseline").value = data.initial_inside; }
  const healthItems = data.cameras.filter(c => config.cameras.some(v => v.id === c.id && v.enabled));
  const healthSignature = healthItems.map(c => `${c.id}:${Dashboard.health(c, data.running).text}`).join();
  if ($("healthBar").dataset.signature !== healthSignature) {
    $("healthBar").dataset.signature = healthSignature;
    $("healthBar").replaceChildren(...healthItems.map(c => {
      const h = Dashboard.health(c, data.running), item = element("span", `health-item ${h.level}`, `${c.name}: ${h.text}`);
      return item;
    }));
  }
  $("connect").hidden = data.running;
  $("disconnect").hidden = !data.running;
  $("start").hidden = data.counting;
  $("stop").hidden = !data.counting;
  $("start").disabled = !data.running || !data.ready || (!online && !playbackEnded);
  for (const button of $("doors").querySelectorAll("button")) button.disabled = data.counting;
  for (const field of [
    "baseline",
    "countName",
    "addCamera",
    "addDoor",
    "settings",
  ])
    $(field).disabled = data.counting;
  for (const camera of data.cameras) {
    const view = views.get(camera.id);
    if (!view) continue;
    view.source = camera;
    const isOnline = camera.status === "online";
    view.status.textContent = camera.status;
    view.status.classList.toggle("online", isOnline);
    view.offline.hidden = isOnline || camera.status === "ended";
    view.offline.textContent = camera.status === "stopped" ? "Disconnected" : camera.error || camera.status;
    view.stats.textContent = data.running && camera.tracking_fps
      ? `${(camera.capture_fps || camera.source_fps)?.toFixed(0) || "—"} fps capture · ${camera.tracking_fps.toFixed(1)} tracking · ${camera.inference_ms} ms`
      : view.camera.enabled
        ? ""
        : "Disabled";
    view.cal.disabled = data.counting || (!isOnline && camera.status !== "ended");
    view.edit.disabled = data.counting;
    if (data.running && !view.image.getAttribute("src"))
      view.image.src = `/api/site/cameras/${camera.id}/preview?t=${Date.now()}`;
    if (!data.running) view.image.removeAttribute("src");
    if (camera.sequence !== undefined && camera.sequence !== view.sequence) {
      view.sequence = camera.sequence;
      view.offset = clockOffset;
      view.motion.update(camera.boxes || [], camera.timestamp);
    }
  }
  for (const door of data.doors) {
    const row = $(`door_counts_${door.id}`);
    if (row) row.textContent = `${door.inflow} in · ${door.outflow} out`;
    const spec = config.doors.find((d) => d.id === door.id),
      floor = $(`door_floor_${door.id}`);
    if (floor && spec) drawFloor(floor, spec, data.floor_tracks?.[door.id]);
  }
  if (data.error) notice(data.error, true);
  else if (data.inside < 0)
    notice(
      "Estimate below zero. Check the starting count and door directions.",
      true,
    );
  else if (data.running && data.cameras.some((c) => c.status === "connecting"))
    notice("Connecting cameras…");
  else if (data.counting && data.seconds > 3 && data.cameras.some((c) =>
    c.status === "online" && c.tracking_fps > 0 && c.tracking_fps < 5))
    notice("Tracking is slow. Reduce cameras or use the fast model.");
  else if (
    data.running && !playbackEnded &&
    online < config.cameras.filter((c) => c.enabled).length
  )
    notice("Some cameras are offline. Coverage is incomplete.");
  else notice();
  const signature = data.events.map((e) => e.id).join();
  if (signature !== lastEvents) {
    lastEvents = signature;
    $("eventCount").textContent = data.inflow + data.outflow;
    $("events").replaceChildren();
    if (!data.events.length)
      $("events").append(element("li", "", "No crossings"));
    for (const event of data.events.slice(-8).reverse()) {
      const li = element("li"),
        door = config.doors.find((d) => d.id === event.door_id);
      li.append(
        element("strong", "", event.direction === "in" ? "In" : "Out"),
        element("span", "", door?.name || event.door_id),
        element("time", "", timeLabel(event.seconds)),
      );
      $("events").append(li);
    }
  }
  if (performance.now() - lastChart > 400) {
    drawTimeline(data.timeline);
    lastChart = performance.now();
  }
  $("elapsed").textContent = timeLabel(data.seconds || 0);
  $("exports").hidden = !data.session_id;
  if (data.session_id) {
    $("report").href = `/api/site/sessions/${data.session_id}/report`;
    $("csv").href = `/api/site/sessions/${data.session_id}/events.csv`;
    $("timelineCsv").href = `/api/site/sessions/${data.session_id}/export/timeline.csv`;
    $("bundle").href = `/api/site/sessions/${data.session_id}/bundle.zip`;
  }
}
function drawTimeline(rows) {
  const svg = $("timeline");
  svg.replaceChildren();
  if (!rows?.length) return;
  const ns = "http://www.w3.org/2000/svg",
    duration = Math.max(10, latest.seconds || 0, rows.at(-1).seconds),
    start = Math.max(0, duration - (Number($("chartWindow").value) || duration)),
    minimum = Math.min(0, ...rows.map((r) => r.inside)),
    maximum = Math.max(1, ...rows.map((r) => r.inside)),
    x = (t) => 45 + ((Math.max(start, t) - start) / (duration - start)) * 930,
    y = (v) => 155 - ((v - minimum) / (maximum - minimum)) * 130;
  const add = (tag, attrs, text) => {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    svg.append(el);
  };
  for (let i = 0; i < 5; i++) {
    const value = minimum + ((maximum - minimum) * i) / 4;
    add("line", {
      x1: 45,
      x2: 975,
      y1: y(value),
      y2: y(value),
      stroke: "#17221b15",
    });
    if (Number.isInteger(value))
      add(
        "text",
        {
          x: 30,
          y: y(value) + 4,
          "text-anchor": "end",
          fill: "#526156",
          "font-size": 11,
        },
        value,
      );
  }
  let path = `M${x(start)} ${y(Dashboard.atTime(rows, start).inside)}`;
  for (const row of rows.filter(r => r.seconds >= start)) path += `H${x(row.seconds)}V${y(row.inside)}`;
  path += `H${x(duration)}`;
  add("path", {
    d: path,
    fill: "none",
    stroke: "#176740",
    "stroke-width": 2.5,
  });
  for (let i = 0; i < 6; i++)
    add(
      "text",
      {
        x: x(start + ((duration - start) * i) / 5),
        y: 185,
        "text-anchor": "middle",
        fill: "#526156",
        "font-size": 11,
      },
      timeLabel(start + ((duration - start) * i) / 5),
    );
  $("chartCursor").min = Math.floor(start);
  $("chartCursor").max = Math.ceil(duration);
  inspectTime(Number($("chartCursor").value));
}
function inspectTime(seconds) {
  const row = Dashboard.atTime(latest.timeline || [], seconds);
  $("chartReading").textContent = `${timeLabel(seconds)} · ${row?.inside ?? 0} inside · ${row?.inflow ?? 0} in · ${row?.outflow ?? 0} out`;
}
$("chartCursor").oninput = event => inspectTime(Number(event.target.value));
$("chartWindow").onchange = () => drawTimeline(latest.timeline);
$("timeline").onpointermove = event => {
  const r = event.currentTarget.getBoundingClientRect(), end = Math.max(10, latest.seconds || 0),
    start = Math.max(0, end - (Number($("chartWindow").value) || end));
  const seconds = start + Math.max(0, Math.min(1, ((event.clientX-r.left)/r.width*1000-45)/930))*(end-start);
  $("chartCursor").value = Math.round(seconds); inspectTime(seconds);
};
function animate() {
  for (const view of views.values()) {
    const c = view.canvas,
      w = c.clientWidth,
      h = c.clientHeight,
      dpr = devicePixelRatio || 1;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
    }
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!view.source || !view.image.naturalWidth) continue;
    const rect = imageRect(
      w,
      h,
      view.image.naturalWidth,
      view.image.naturalHeight,
    );
    ctx.save();
    ctx.translate(rect.x, rect.y);
    const door = config.doors.find((d) => d.id === view.camera.door_id);
    if (
      door?.mode === "primary" &&
      (!door.primary_camera || door.primary_camera === view.camera.id)
    )
      drawGate(
        ctx,
        view.camera.line_start,
        view.camera.line_end,
        view.camera.reverse,
        rect.w,
        rect.h,
      );
    for (const person of view.motion.at(
      performance.now() / 1000 - view.offset - view.camera.latency_ms/1000,
    )) {
      const [x1, y1, x2, y2] = person.box,
        x = x1 * rect.w,
        y = y1 * rect.h,
        bw = (x2 - x1) * rect.w,
        bh = (y2 - y1) * rect.h;
      ctx.globalAlpha = person.alpha;
      ctx.strokeStyle = "#d9e2d3";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x, y, bw, bh);
      if (!display.labels) continue;
      ctx.fillStyle = "#0b3324dd";
      ctx.fillRect(x, y - 19, 28, 18);
      ctx.fillStyle = "#fcfbf6";
      ctx.font = "11px Arial";
      ctx.fillText((person.global_id ?? person.id) + 1, x + 6, y - 6);
    }
    ctx.restore();
  }
  drawingFrame = requestAnimationFrame(animate);
}
function connectState() {
  clearTimeout(retry);
  socket = new WebSocket(
    `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/site/stream`,
  );
  socket.onmessage = (event) => applyState(JSON.parse(event.data));
  socket.onclose = () => {
    notice("Connection lost. Reconnecting…", true);
    retry = setTimeout(connectState, 1500);
  };
  socket.onerror = () => {};
}
function modalSources() {
  const kind = $("cameraKind").value;
  for (const [name, value] of [
    ["usbFields", "usb"],
    ["networkFields", "network"],
    ["recordingFields", "recording"],
  ])
    $(name).hidden = kind !== value;
}
function openCamera(camera = null) {
  if (!config.doors.length) { config.doors.push(defaultDoor()); renderConfig(); }
  cameraEdit = camera
    ? clone(camera)
    : {
        id: id("camera"),
        name: `Camera ${config.cameras.length + 1}`,
        door_id: config.doors[0]?.id || "",
        kind: "usb",
        device: 0,
        url: "",
        enabled: true,
        latency_ms: 0,
        line_start: [0.15, 0.6],
        line_end: [0.85, 0.6],
        reverse: false,
        floor_points: null,
        crop: null,
      };
  $("cameraHeading").textContent = camera ? "Edit camera" : "Add camera";
  $("cameraName").value = cameraEdit.name;
  $("cameraKind").value = cameraEdit.kind;
  $("usbDevice").value = cameraEdit.device;
  $("streamUrl").value = cameraEdit.url || "";
  $("cameraUser").value = "";
  $("cameraPassword").value = "";
  $("cameraPassword").placeholder = cameraEdit.has_credentials
    ? "Unchanged"
    : "";
  $("cameraDelay").value = cameraEdit.latency_ms;
  $("cameraEnabled").checked = cameraEdit.enabled;
  $("recordingPath").value = "";
  $("recordingName").textContent = cameraEdit.media_id
    ? "Recording selected"
    : "";
  $("removeCamera").hidden = !camera;
  $("cameraDoor").replaceChildren();
  for (const door of config.doors) {
    const option = element("option", "", door.name);
    option.value = door.id;
    $("cameraDoor").append(option);
  }
  $("cameraDoor").value = cameraEdit.door_id;
  modalSources();
  formError("cameraError");
  $("cameraDialog").showModal();
}
$("cameraKind").onchange = modalSources;
$("testVideo").onclick = async () => {
  const button = $("testVideo");
  button.disabled = true;
  try {
    const media = await api("/api/samples/two-couples", {});
    cameraEdit.media_id = media.id;
    cameraEdit.line_start = media.attribution.line[0];
    cameraEdit.line_end = media.attribution.line[1];
    $("recordingName").textContent = media.name;
  } catch (error) {
    formError("cameraError", error);
  } finally {
    button.disabled = false;
  }
};
$("cameraForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const draft = clone(config),
      camera = {
        ...cameraEdit,
        name: $("cameraName").value.trim(),
        door_id: $("cameraDoor").value,
        kind: $("cameraKind").value,
        device: Number($("usbDevice").value),
        url: $("streamUrl").value.trim(),
        username: $("cameraUser").value,
        password: $("cameraPassword").value,
        latency_ms: Number($("cameraDelay").value),
        enabled: $("cameraEnabled").checked,
      };
    delete camera.has_credentials;
    if (!draft.doors.length) {
      const door = defaultDoor();
      draft.doors.push(door);
      camera.door_id = door.id;
    }
    if (camera.kind === "recording" && $("recordingPath").value.trim()) {
      const media = await api("/api/media/local", {
        path: $("recordingPath").value.trim(),
      });
      camera.media_id = media.id;
    }
    if (camera.kind === "recording" && !camera.media_id)
      throw new Error("Choose a recording.");
    const index = draft.cameras.findIndex((c) => c.id === camera.id);
    if (index < 0) draft.cameras.push(camera);
    else draft.cameras[index] = camera;
    const door = draft.doors.find((d) => d.id === camera.door_id);
    if (!door.primary_camera) door.primary_camera = camera.id;
    await saveConfig(draft);
    $("cameraDialog").close();
  } catch (error) {
    formError("cameraError", error);
  } finally {
    button.disabled = false;
  }
};
$("removeCamera").onclick = async () => {
  try {
    const draft = clone(config);
    draft.cameras = draft.cameras.filter((c) => c.id !== cameraEdit.id);
    for (const door of draft.doors)
      if (door.primary_camera === cameraEdit.id)
        door.primary_camera =
          draft.cameras.find((c) => c.door_id === door.id)?.id || "";
    await saveConfig(draft);
    $("cameraDialog").close();
  } catch (error) {
    formError("cameraError", error);
  }
};
function doorMode() {
  const combined = $("doorMode").value === "fused";
  $("floorFields").hidden = !combined;
  $("primaryField").hidden = combined;
  drawFloorLine();
}
function openDoor(door = null) {
  doorEdit = door
    ? clone(door)
    : defaultDoor(`Door ${config.doors.length + 1}`);
  $("doorHeading").textContent = door ? "Edit door" : "Add door";
  $("doorName").value = doorEdit.name;
  $("doorMode").value = doorEdit.mode;
  $("floorWidth").value = doorEdit.width;
  $("floorDepth").value = doorEdit.depth;
  $("mergeDistance").value = doorEdit.merge_distance;
  $("viewSkew").value = Math.round(doorEdit.max_skew * 1000);
  $("doorPrimary").replaceChildren();
  for (const camera of config.cameras.filter(
    (c) => c.door_id === doorEdit.id,
  )) {
    const option = element("option", "", camera.name);
    option.value = camera.id;
    $("doorPrimary").append(option);
  }
  $("doorPrimary").value = doorEdit.primary_camera;
  $("removeDoor").hidden = !door;
  formError("doorError");
  $("doorDialog").showModal();
  doorMode();
}
$("doorMode").onchange = doorMode;
function drawFloorLine() {
  if (!doorEdit) return;
  const c = $("floorLine"),
    ctx = c.getContext("2d");
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.fillStyle = "#d9e2d3";
  ctx.fillRect(0, 0, c.width, c.height);
  drawGate(
    ctx,
    doorEdit.line_start,
    doorEdit.line_end,
    doorEdit.reverse,
    c.width,
    c.height,
  );
  ctx.fillStyle = "#17221b";
  ctx.font = "18px Arial";
  for (const [label, x, y] of [
    ["1", 15, 27],
    ["2", c.width - 27, 27],
    ["3", c.width - 27, c.height - 15],
    ["4", 15, c.height - 15],
  ])
    ctx.fillText(label, x, y);
}
let floorDrag = null;
$("floorLine").onpointerdown = (event) => {
  const r = event.target.getBoundingClientRect(),
    p = [
      (event.clientX - r.left) / r.width,
      (event.clientY - r.top) / r.height,
    ];
  floorDrag =
    Math.hypot(p[0] - doorEdit.line_start[0], p[1] - doorEdit.line_start[1]) <
    Math.hypot(p[0] - doorEdit.line_end[0], p[1] - doorEdit.line_end[1])
      ? "line_start"
      : "line_end";
  event.target.setPointerCapture(event.pointerId);
  doorEdit[floorDrag] = p;
  drawFloorLine();
};
$("floorLine").onpointermove = (event) => {
  if (!floorDrag) return;
  const r = event.target.getBoundingClientRect();
  doorEdit[floorDrag] = [
    Math.max(0, Math.min(1, (event.clientX - r.left) / r.width)),
    Math.max(0, Math.min(1, (event.clientY - r.top) / r.height)),
  ];
  drawFloorLine();
};
$("floorLine").onpointerup = () => (floorDrag = null);
$("reverseFloor").onclick = () => {
  doorEdit.reverse = !doorEdit.reverse;
  drawFloorLine();
};
$("doorForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const draft = clone(config),
      door = {
        ...doorEdit,
        name: $("doorName").value.trim(),
        mode: $("doorMode").value,
        primary_camera: $("doorPrimary").value,
        width: Number($("floorWidth").value),
        depth: Number($("floorDepth").value),
        merge_distance: Number($("mergeDistance").value),
        max_skew: Number($("viewSkew").value) / 1000,
      };
    const index = draft.doors.findIndex((d) => d.id === door.id);
    if (index < 0) draft.doors.push(door);
    else draft.doors[index] = door;
    await saveConfig(draft);
    $("doorDialog").close();
  } catch (error) {
    formError("doorError", error);
  }
};
$("removeDoor").onclick = async () => {
  try {
    if (config.cameras.some((c) => c.door_id === doorEdit.id))
      throw new Error("Move or remove this door’s cameras first.");
    const draft = clone(config);
    draft.doors = draft.doors.filter((d) => d.id !== doorEdit.id);
    await saveConfig(draft);
    $("doorDialog").close();
  } catch (error) {
    formError("doorError", error);
  }
};
function setCalibrationMode(mode) {
  calibration.mode = mode;
  const camera = calibration.camera;
  calibration.points =
    mode === "floor"
      ? clone(camera.floor_points || [])
      : mode === "crop"
        ? camera.crop
          ? [
              [camera.crop[0], camera.crop[1]],
              [camera.crop[2], camera.crop[3]],
            ]
          : []
        : [clone(camera.line_start), clone(camera.line_end)];
  for (const [key, value] of [
    ["calLine", "line"],
    ["calFloor", "floor"],
    ["calCrop", "crop"],
  ])
    $(key).setAttribute("aria-selected", String(mode === value));
  $("calibrationHint").textContent =
    mode === "floor"
      ? "Click the same floor corners in every view: 1 → 2 → 3 → 4."
      : mode === "crop"
        ? "Select two corners around the detection area."
        : "Drag endpoints. The arrow points inside.";
  $("floorReference").hidden = mode !== "floor";
  $("reverseCalibration").hidden = mode !== "line";
  formError("calibrationError");
  drawCalibration();
}
function openCalibration(camera) {
  calibration = { camera: clone(camera), mode: "line", points: [], drag: null };
  $("calibrationTitle").textContent = camera.name;
  $("calibrationImage").src =
    `/api/site/cameras/${camera.id}/frame?t=${Date.now()}`;
  $("calibrationDialog").showModal();
  setCalibrationMode(
    config.doors.find((d) => d.id === camera.door_id)?.mode === "fused"
      ? "floor"
      : "line",
  );
}
$("calibrationImage").onload = drawCalibration;
function calibrationRect() {
  const c = $("calibrationCanvas"),
    img = $("calibrationImage");
  return imageRect(
    c.clientWidth,
    c.clientHeight,
    img.naturalWidth || 1280,
    img.naturalHeight || 720,
  );
}
function calibrationPoint(event) {
  const bounds = $("calibrationCanvas").getBoundingClientRect(),
    r = calibrationRect();
  return [
    Math.max(0, Math.min(1, (event.clientX - bounds.left - r.x) / r.w)),
    Math.max(0, Math.min(1, (event.clientY - bounds.top - r.y) / r.h)),
  ];
}
function drawCalibration() {
  if (!calibration) return;
  const c = $("calibrationCanvas"),
    dpr = devicePixelRatio || 1;
  c.width = Math.round(c.clientWidth * dpr);
  c.height = Math.round(c.clientHeight * dpr);
  const ctx = c.getContext("2d"),
    r = calibrationRect();
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, c.clientWidth, c.clientHeight);
  ctx.translate(r.x, r.y);
  if (calibration.mode === "line") {
    drawGate(ctx, ...calibration.points, calibration.camera.reverse, r.w, r.h);
    return;
  }
  const points = calibration.points.map((p) => [p[0] * r.w, p[1] * r.h]);
  ctx.strokeStyle = "#dceab8";
  ctx.fillStyle = "#d9e2d333";
  ctx.lineWidth = 2;
  if (calibration.mode === "crop" && points.length === 2) {
    ctx.fillRect(
      points[0][0],
      points[0][1],
      points[1][0] - points[0][0],
      points[1][1] - points[0][1],
    );
    ctx.strokeRect(
      points[0][0],
      points[0][1],
      points[1][0] - points[0][0],
      points[1][1] - points[0][1],
    );
  } else if (points.length) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (const p of points.slice(1)) ctx.lineTo(...p);
    if (points.length === 4) ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }
  for (const [i, p] of points.entries()) {
    ctx.fillStyle = "#dceab8";
    ctx.beginPath();
    ctx.arc(...p, 6, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = "bold 15px Arial";
    ctx.fillText(i + 1, p[0] + 10, p[1] - 10);
  }
}
$("calibrationCanvas").onpointerdown = (event) => {
  const p = calibrationPoint(event),
    limit = calibration.mode === "floor" ? 4 : 2;
  if (calibration.points.length < limit) {
    calibration.points.push(p);
    calibration.drag = calibration.points.length - 1;
  } else {
    let best = Infinity;
    calibration.points.forEach((q, i) => {
      const dist = Math.hypot(q[0] - p[0], q[1] - p[1]);
      if (dist < best) {
        best = dist;
        calibration.drag = i;
      }
    });
    calibration.points[calibration.drag] = p;
  }
  event.target.setPointerCapture(event.pointerId);
  drawCalibration();
};
$("calibrationCanvas").onpointermove = (event) => {
  if (calibration?.drag === null) return;
  calibration.points[calibration.drag] = calibrationPoint(event);
  drawCalibration();
};
$("calibrationCanvas").onpointerup = () => {
  if (calibration) calibration.drag = null;
};
for (const [key, mode] of [
  ["calLine", "line"],
  ["calFloor", "floor"],
  ["calCrop", "crop"],
])
  $(key).onclick = () => setCalibrationMode(mode);
$("resetCalibration").onclick = () => {
  calibration.points =
    calibration.mode === "line"
      ? [
          [0.15, 0.6],
          [0.85, 0.6],
        ]
      : [];
  drawCalibration();
};
$("reverseCalibration").onclick = () => {
  calibration.camera.reverse = !calibration.camera.reverse;
  drawCalibration();
};
$("saveCalibration").onclick = async () => {
  try {
    const draft = clone(config),
      camera = draft.cameras.find((c) => c.id === calibration.camera.id),
      p = calibration.points;
    if (calibration.mode === "floor") {
      if (p.length !== 4) throw new Error("Select four floor corners.");
      camera.floor_points = p;
    } else if (calibration.mode === "crop") {
      if (p.length === 1) throw new Error("Select two corners.");
      camera.crop =
        p.length === 0
          ? null
          : [
              Math.min(p[0][0], p[1][0]),
              Math.min(p[0][1], p[1][1]),
              Math.max(p[0][0], p[1][0]),
              Math.max(p[0][1], p[1][1]),
            ];
    } else {
      camera.line_start = p[0];
      camera.line_end = p[1];
      camera.reverse = calibration.camera.reverse;
    }
    await saveConfig(draft);
    $("calibrationDialog").close();
  } catch (error) {
    formError("calibrationError", error);
  }
};
$("settings").onclick = () => {
  $("siteModel").value = config.tracking.model;
  $("siteFps").value = config.target_fps;
  $("siteDevice").value = config.device;
  formError("settingsError");
  $("siteSettings").showModal();
};
$("siteSettingsForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const draft = clone(config);
    draft.tracking.model = $("siteModel").value;
    draft.target_fps = Number($("siteFps").value);
    draft.device = $("siteDevice").value;
    await saveConfig(draft);
    $("siteSettings").close();
  } catch (error) {
    formError("settingsError", error);
  }
};
$("addCamera").onclick = () => openCamera();
let correctionId;
$("adjustCount").onclick = () => {
  correctionId = crypto.randomUUID();
  $("adjustDelta").value = 1; $("adjustReason").value = "";
  formError("adjustError"); $("adjustDialog").showModal();
};
$("adjustForm").onsubmit = async event => {
  event.preventDefault(); const button = event.submitter; button.disabled = true;
  try {
    await api("/api/site/count/adjust", {id:correctionId, delta:Number($("adjustDelta").value), reason:$("adjustReason").value});
    $("adjustDialog").close();
  } catch (error) { formError("adjustError", error); }
  finally { button.disabled = false; }
};
$("operatorMode").onclick = () => { display.operator = !display.operator; saveDisplay(); };
$("showLabels").onchange = event => { display.labels = event.target.checked; saveDisplay(); };
$("leaveFocus").onclick = () => { display.focused = null; saveDisplay(); };
$("resetLayout").onclick = () => { display.order = []; display.focused = null; saveDisplay(); };
$("addDoor").onclick = () => openDoor();
for (const [key, path] of [
  ["connect", "/api/site/start"],
  ["disconnect", "/api/site/stop"],
  ["stop", "/api/site/count/stop"],
])
  $(key).onclick = async () => {
    const button = $(key);
    button.disabled = true;
    try {
      await api(path, {});
      notice();
    } catch (error) {
      notice(error.message, true);
    } finally {
      button.disabled = false;
    }
  };
$("start").onclick = async () => {
  const button = $("start");
  button.disabled = true;
  try {
    await api("/api/site/count/start", {
      name: $("countName").value,
      initial_inside: Number($("baseline").value),
    });
    notice();
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};
$("history").onclick = () => { location.href = "/reports"; };
for (const button of document.querySelectorAll("[data-close]"))
  button.onclick = () => $(button.dataset.close).close();
window.addEventListener("resize", () => {
  if (calibration) drawCalibration();
});
window.addEventListener("pagehide", () => {
  clearTimeout(retry);
  socket?.close();
  cancelAnimationFrame(drawingFrame);
});
try {
  config = await api("/api/site/config");
  renderConfig();
  connectState();
  animate();
} catch (error) {
  notice(error.message, true);
}
