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
let services = { presets: [] };
let configSaving = false,
  starting = false;
let setupTesting = false,
  walkSession,
  walkDoor;
let noticeUntil = 0;
let display;
try {
  display = Dashboard.preferences(
    JSON.parse(localStorage.getItem("traftrac.dashboard") || "null"),
  );
} catch {
  display = Dashboard.preferences(null);
}
function saveDisplay() {
  try {
    localStorage.setItem("traftrac.dashboard", JSON.stringify(display));
  } catch {}
  applyDisplay();
}
function applyDisplay() {
  document.body.classList.toggle("operator-mode", display.operator);
  $("operatorMode").setAttribute("aria-pressed", String(display.operator));
  $("operatorMode").textContent = display.operator
    ? "Exit operator mode"
    : "Operator mode";
  $("showLabels").checked = display.labels;
  $("leaveFocus").hidden = !display.focused;
  $("cameras").classList.toggle("has-focus", !!display.focused);
  for (const item of Dashboard.ordered(config?.cameras || [], display.order)) {
    const view = views.get(item.id);
    if (!view) continue;
    $("group_" + item.door_id).append(view.card);
    $("group_" + item.door_id).parentElement.hidden =
      !!display.focused &&
      views.get(display.focused)?.camera.door_id !== item.door_id;
    view.card.hidden = !!display.focused && display.focused !== item.id;
    view.focus.textContent =
      display.focused === item.id ? "All cameras" : "Focus";
    view.focus.setAttribute(
      "aria-pressed",
      String(display.focused === item.id),
    );
  }
}
function moveView(cameraId, delta) {
  const list = Dashboard.ordered(config.cameras, display.order).map(
    (c) => c.id,
  );
  const index = list.indexOf(cameraId),
    siblings = list.filter(
      (id) =>
        views.get(id).camera.door_id === views.get(cameraId).camera.door_id,
    ),
    target = list.indexOf(siblings[siblings.indexOf(cameraId) + delta]);
  if (index < 0 || target < 0 || target >= list.length) return;
  [list[index], list[target]] = [list[target], list[index]];
  display.order = list;
  saveDisplay();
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
function notice(text = "", error = false, automatic = false) {
  if (automatic && performance.now() < noticeUntil) return;
  if (!automatic) noticeUntil = error ? performance.now() + 8000 : 0;
  $("notice").textContent = text;
  $("notice").hidden = !text;
  $("notice").classList.toggle("error", error);
}
function liveNotice(text = "", error = false) {
  notice(text, error, true);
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
  if (configSaving) throw new Error("Camera settings are being saved.");
  configSaving = true;
  const controls = [
    ...document.querySelectorAll(
      "dialog[open] button, dialog[open] input, dialog[open] select",
    ),
  ];
  const disabled = controls.map((control) => control.disabled);
  controls.forEach((control) => (control.disabled = true));
  if (latest.cameras) applyState(latest);
  try {
    config = await api("/api/site/config", draft, "PUT");
    renderConfig();
    notice();
  } finally {
    configSaving = false;
    controls.forEach((control, index) => (control.disabled = disabled[index]));
    if (latest.cameras) applyState(latest);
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
  const setupSelection = $("setupCamera").value;
  $("setupCamera").replaceChildren(
    ...config.cameras.map((camera) => {
      const option = element(
        "option",
        "",
        config.doors.find((d) => d.id === camera.door_id).name +
          " · " +
          camera.name,
      );
      option.value = camera.id;
      return option;
    }),
  );
  if (config.cameras.some((c) => c.id === setupSelection))
    $("setupCamera").value = setupSelection;
  for (const door of config.doors) {
    const section = element("section", "door-views"),
      title = element("h2", "door-title", door.name),
      totals = element("span"),
      grid = element("div", "camera-grid");
    grid.id = "group_" + door.id;
    totals.id = "totals_" + door.id;
    title.append(totals);
    section.append(title, grid);
    $("cameras").append(section);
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
    if (door.mode === "fused") {
      const spread = element("p", "muted", "No matched points");
      spread.id = `spread_${door.id}`;
      card.append(spread);
    }
    $("doors").append(card);
  }
  for (const camera of config.cameras) {
    const card = element("article", "camera-card"),
      header = element("header"),
      label = element("div"),
      name = element("h3", "", camera.name),
      door = config.doors.find((d) => d.id === camera.door_id);
    label.append(name);
    const tools = element("div", "camera-tools"),
      cal = element("button", "button small secondary", "Calibrate"),
      edit = element("button", "button small secondary", "Edit"),
      focus = element("button", "button small secondary", "Focus"),
      previous = element("button", "text-button reorder", "←"),
      next = element("button", "text-button reorder", "→");
    previous.setAttribute("aria-label", `Move ${camera.name} earlier`);
    next.setAttribute("aria-label", `Move ${camera.name} later`);
    previous.hidden = next.hidden = config.cameras.length < 2;
    previous.onclick = () => moveView(camera.id, -1);
    next.onclick = () => moveView(camera.id, 1);
    focus.setAttribute("aria-label", `Focus ${camera.name}`);
    focus.onclick = () => {
      display.focused = display.focused === camera.id ? null : camera.id;
      saveDisplay();
    };
    cal.onclick = () => openCalibration(camera);
    edit.onclick = () => openCamera(camera);
    cal.classList.add("setup-control");
    edit.classList.add("setup-control");
    tools.append(previous, next, focus, cal, edit);
    header.append(label, tools);
    const picture = element("div", "camera-picture"),
      image = element("img"),
      canvas = element("canvas"),
      offline = element("div", "camera-offline", "Disconnected");
    canvas.setAttribute("aria-hidden", "true");
    image.alt = camera.name;
    const full = element("button", "button small secondary", "Full screen"),
      badge = element("span", "live-badge"),
      warning = element("div", "feed-warning");
    full.onclick = () =>
      picture.requestFullscreen().catch((e) => notice(e.message, true));
    tools.append(full);
    picture.append(image, canvas, offline, badge, warning);
    const footer = element("div", "camera-meta"),
      status = element("span", "camera-status", "Disconnected"),
      stats = element("span", "", camera.enabled ? "" : "Disabled");
    footer.append(status, stats);
    card.append(header, picture, footer);
    $("group_" + camera.door_id).append(card);
    views.set(camera.id, {
      badge,
      warning,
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
  if (!config.cameras.some((c) => c.id === display.focused))
    display.focused = null;
  applyDisplay();
  if (latest.cameras) applyState(latest);
}
function drawFloor(svg, door, points, observations = []) {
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
  for (const point of observations) {
    const index = config.cameras
      .filter((c) => c.door_id === door.id)
      .findIndex((c) => c.id === point.camera);
    add("circle", {
      cx: 8 + point.point[0] * 184,
      cy: 8 + point.point[1] * 114,
      r: 6 + index * 2,
      fill: "none",
      stroke: ["#35639b", "#9b3c2d", "#815190"][index % 3],
      "stroke-width": 1.5,
    });
  }
}
let lastEvents = "",
  lastChart = 0;
function applyState(data) {
  if (
    data.counting &&
    (!latest.counting || latest.session_id !== data.session_id)
  ) {
    display.labels = !!data.is_test;
    $("showLabels").checked = display.labels;
  }
  if (latest.counting && !data.counting) {
    $("baseline").value = "";
    $("testCount").checked = !!latest.is_test;
  }
  latest = data;
  const busy =
    data.counting ||
    data.saving ||
    data.preparing ||
    data.configuring ||
    configSaving ||
    starting;
  const clockOffset = performance.now() / 1000 - data.server_time;
  for (const [key, value] of Object.entries({
    inside: data.inside,
    inflow: data.inflow,
    outflow: data.outflow,
  }))
    $(key).textContent = value ?? 0;
  const online = data.cameras.filter((c) => c.status === "online").length;
  const enabled = config.cameras.filter((c) => c.enabled);
  const playbackEnded =
    enabled.length > 0 &&
    enabled.every(
      (c) =>
        c.kind === "recording" &&
        data.cameras.some((v) => v.id === c.id && v.status === "ended"),
    );
  $("connection").textContent = data.running
    ? playbackEnded
      ? "Playback finished"
      : `${online}/${enabled.length} online`
    : "Disconnected";
  $("connection").classList.toggle("running", data.counting);
  if (data.saving) $("connection").textContent = "Saving count…";
  if (data.preparing || starting)
    $("connection").textContent = "Starting count…";
  else if (data.configuring || configSaving)
    $("connection").textContent = "Updating cameras…";
  const recording = enabled.some((c) => c.kind === "recording");
  if (recording) $("testCount").checked = true;
  $("testCount").disabled = busy || recording;
  $("serviceLabel").textContent =
    ($("testCount").checked ? "Test · " : "") +
    ($("countName").value || "Service") +
    " " +
    $("scheduled").value;
  $("serviceOptions").hidden = data.counting;
  document.body.classList.toggle("counting", data.counting);
  $("adjustCount").hidden = !data.counting;
  $("peak").textContent = data.session_id ? data.peak : "—";
  $("uncertain").hidden = !data.needs_check && data.inside >= 0;
  const phase =
    data.error || data.storage_error
      ? "Interrupted"
      : data.saving
        ? "Saving"
        : data.counting
          ? data.is_test
            ? "Test · Counting"
            : "Counting"
          : data.running
            ? "Preview"
            : "Disconnected";
  const now = new Date(),
    hm = now.toTimeString().slice(0, 5);
  const next = services.presets
    .filter((p) => p.time >= hm)
    .sort((a, b) => a.time.localeCompare(b.time))[0];
  const ready = config.doors.filter((d) => {
    const cams = enabled.filter((c) => c.door_id === d.id);
    return (
      cams.length &&
      cams.every(
        (c) =>
          data.cameras.some(
            (v) =>
              v.id === c.id &&
              v.status === "online" &&
              !v.issue &&
              v.age_ms < 1500 &&
              v.sequence !== undefined,
          ) &&
          (d.mode !== "fused" || c.floor_points?.length === 4),
      )
    );
  }).length;
  $("today").textContent = [
    data.name ||
      (next
        ? "Next saved time · " + next.name + " " + next.time
        : now.toLocaleDateString([], {
            weekday: "long",
            month: "short",
            day: "numeric",
          })),
    config.doors.length === 1
      ? ready
        ? "Door ready"
        : "Check door"
      : ready + "/" + config.doors.length + " doors ready",
  ].join(" · ");
  $("adjustCount").disabled = !data.counting;
  $("setup").disabled = busy;
  $("servicePreset").disabled = busy;
  $("savePreset").disabled = busy;
  $("setupConnect").disabled = data.running || busy;
  $("setupAdd").disabled = busy;
  $("setupCamera").disabled = busy;
  $("syncViews").disabled = busy || !data.running;
  $("setupCalibrate").disabled = busy || !data.running;
  $("setupTest").disabled =
    busy ||
    !data.ready ||
    !data.cameras.some(
      (c) =>
        c.id === $("setupCamera").value &&
        ["online", "ended"].includes(c.status),
    );
  $("setupTest").hidden = data.counting;
  $("setupFinish").hidden = !data.counting;
  const checked = data.doors.find((d) => d.id === walkDoor);
  const directions = data.events
    .filter((e) => e.door_id === walkDoor)
    .map((e) => e.direction);
  const cam = config.cameras.find((c) => c.id === $("setupCamera").value);
  if (checked && cam?.door_id === walkDoor && data.session_id === walkSession) {
    let verdict;
    if (checked.inflow > 1 || checked.outflow > 1)
      verdict = "Extra crossings. Repeat with one person.";
    else if (directions[0] === "out")
      verdict = "Exit first. Check the arrow and repeat.";
    else if (directions.join() === "in,out")
      verdict = "Passed both directions.";
    else if (checked.inflow === 1)
      verdict = data.counting ? "Walk back out." : "Exit missing.";
    else verdict = data.counting ? "Walk inside." : "Entry missing.";
    $("setupResult").textContent =
      checked.name +
      " · " +
      checked.inflow +
      " in · " +
      checked.outflow +
      " out · " +
      verdict;
  } else
    $("setupResult").textContent = cam
      ? "Ready to test " + config.doors.find((d) => d.id === cam.door_id).name
      : "Choose a camera.";
  if ($("setupDialog").open && cam && data.running) {
    const view = views.get(cam.id);
    if (view?.image.naturalWidth) {
      const target = $("walkPreview");
      target.hidden = false;
      const ctx = target.getContext("2d"),
        r = imageRect(
          target.width,
          target.height,
          view.image.naturalWidth,
          view.image.naturalHeight,
        );
      ctx.clearRect(0, 0, target.width, target.height);
      ctx.drawImage(view.image, r.x, r.y, r.w, r.h);
      if (view.canvas.width)
        ctx.drawImage(view.canvas, 0, 0, target.width, target.height);
    }
  } else $("walkPreview").hidden = true;
  $("setupSources").textContent =
    enabled.length === 1
      ? "1 camera enabled"
      : enabled.length + " cameras enabled";
  $("adjustmentNote").hidden = !data.adjustment;
  $("adjustmentNote").textContent =
    `Corrections: ${data.adjustment > 0 ? "+" : ""}${data.adjustment || 0}`;
  if (data.counting && data.name) {
    $("countName").value = data.name;
    $("baseline").value = data.initial_inside;
  }
  const healthItems = data.cameras.filter((c) =>
    config.cameras.some((v) => v.id === c.id && v.enabled),
  );
  const healthSignature = healthItems
    .map((c) => `${c.id}:${Dashboard.health(c, data.running).text}`)
    .join();
  if ($("healthBar").dataset.signature !== healthSignature) {
    $("healthBar").dataset.signature = healthSignature;
    $("healthBar").replaceChildren(
      ...healthItems.map((c) => {
        const h = Dashboard.health(c, data.running),
          item = element(
            "span",
            `health-item ${h.level}`,
            `${c.name}: ${h.text}`,
          );
        return item;
      }),
    );
  }
  if (!data.session_id) $("inside").textContent = "—";
  $("inside").parentElement.querySelector("span").textContent =
    data.session_id && !data.counting
      ? data.is_test
        ? "Last test"
        : "Last count"
      : "Estimated inside";
  $("connect").hidden = data.running;
  $("disconnect").hidden = !data.running;
  $("start").hidden = data.counting;
  $("stop").hidden = !data.counting;
  $("start").disabled =
    busy || !data.running || !data.ready || (!online && !playbackEnded);
  for (const button of $("doors").querySelectorAll("button"))
    button.disabled = busy;
  for (const field of [
    "scheduled",
    "countName",
    "addCamera",
    "addDoor",
    "settings",
  ])
    $(field).disabled = busy;
  for (const camera of data.cameras) {
    const view = views.get(camera.id);
    if (!view) continue;
    view.source = camera;
    const isOnline = camera.status === "online";
    const gap = data.coverage?.find(
      (g) => g.camera_id === camera.id && g.end == null,
    );
    if (!isOnline && data.running) view.lost ??= performance.now();
    else view.lost = null;
    if (camera.boxes?.some((b) => b.clipped || b.box[3] >= 0.997))
      view.clipped = performance.now();
    const issue = gap?.kind || camera.issue;
    const message =
      !isOnline &&
      data.running &&
      view.camera.enabled &&
      camera.status !== "ended"
        ? "Offline " +
          timeLabel(
            gap
              ? data.seconds - gap.start
              : (performance.now() - view.lost) / 1000,
          ) +
          " · Check power or connection"
        : {
            alignment: "Views disagree · Check floor corners",
            timing: "Views out of sync · Check delay",
            slow: "Tracking slow · Lower resolution",
            stale: "Frames delayed · Check connection",
          }[issue] ||
          (performance.now() - view.clipped < 700
            ? view.camera.crop
              ? "Feet cut off · Widen crop"
              : "Feet cut off · Tilt camera down"
            : "");
    view.warning.textContent = message;
    view.warning.hidden = !message;
    view.badge.textContent =
      phase +
      (data.counting
        ? " · " +
          data.inside +
          " inside" +
          (data.needs_check ? " · Check headcount" : "")
        : "");
    view.status.textContent = camera.status;
    view.status.classList.toggle("online", isOnline);
    view.offline.hidden = isOnline || camera.status === "ended";
    view.offline.textContent =
      camera.status === "stopped"
        ? "Disconnected"
        : camera.error || camera.status;
    view.stats.textContent =
      data.running && camera.tracking_fps
        ? `${(camera.capture_fps || camera.source_fps)?.toFixed(0) || "—"} fps capture · ${camera.tracking_fps.toFixed(1)} tracking · ${camera.inference_ms} ms`
        : view.camera.enabled
          ? ""
          : "Disabled";
    view.cal.disabled = busy || (!isOnline && camera.status !== "ended");
    view.edit.disabled = busy;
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
    const totals = $("totals_" + door.id);
    if (totals)
      totals.textContent =
        phase +
        (data.session_id
          ? " · " + door.inflow + " in · " + door.outflow + " out"
          : "");
    const row = $(`door_counts_${door.id}`);
    if (row) row.textContent = `${door.inflow} in · ${door.outflow} out`;
    const spec = config.doors.find((d) => d.id === door.id),
      floor = $(`door_floor_${door.id}`);
    if (floor && spec)
      drawFloor(
        floor,
        spec,
        data.floor_tracks?.[door.id],
        data.floor_observations?.[door.id],
      );
    const spread = $(`spread_${door.id}`),
      value = data.alignment_spread?.[door.id];
    if (spread)
      spread.textContent =
        value == null
          ? "No matched points"
          : `Matched point spread: ${value.toFixed(2)} m`;
  }
  if (data.storage_error) liveNotice(data.storage_error, true);
  else if (data.error) liveNotice(data.error, true);
  else if (data.preparing || starting) liveNotice("Starting count…");
  else if (data.configuring || configSaving) liveNotice("Updating cameras…");
  else if (data.inside < 0)
    liveNotice(
      "Estimate below zero. Check the starting count and door directions.",
      true,
    );
  else if (data.running && data.cameras.some((c) => c.status === "connecting"))
    liveNotice("Connecting cameras…");
  else if (
    data.counting &&
    data.seconds > 3 &&
    data.cameras.some(
      (c) => c.status === "online" && c.tracking_fps > 0 && c.tracking_fps < 5,
    )
  )
    liveNotice("Tracking is slow. Reduce cameras or use the fast model.");
  else if (
    data.running &&
    !playbackEnded &&
    online < config.cameras.filter((c) => c.enabled).length
  )
    liveNotice("Some cameras are offline. Coverage is incomplete.");
  else if (data.clip_error) liveNotice(data.clip_error);
  else if (data.storage_delay_ms > 2000)
    liveNotice(`${data.pending_events} crossings awaiting storage.`);
  else liveNotice();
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
        element("time", "", clock(event.seconds)),
      );
      const review = element("a", "", "Review");
      review.href = `/review?session=${data.session_id}&event=${event.id}`;
      review.target = "_blank";
      review.rel = "noopener";
      li.append(review);
      $("events").append(li);
    }
  }
  if (
    performance.now() - lastChart > 750 &&
    !$("timeline").querySelector("a:hover,a:focus")
  ) {
    drawTimeline(data.timeline);
    lastChart = performance.now();
  }
  $("elapsed").textContent = timeLabel(data.seconds || 0);
  $("exports").hidden = !data.session_id;
  if (data.session_id) {
    $("report").href = `/api/site/sessions/${data.session_id}/report`;
    $("csv").href = `/api/site/sessions/${data.session_id}/events.csv`;
    $("timelineCsv").href =
      `/api/site/sessions/${data.session_id}/export/timeline.csv`;
    $("bundle").href = `/api/site/sessions/${data.session_id}/bundle.zip`;
  }
}
function clock(t) {
  return latest.started_at && !latest.is_test
    ? new Date(Date.parse(latest.started_at) + t * 1000).toLocaleTimeString()
    : timeLabel(t);
}
const chartEvents = new Map();
let chartSession;
function drawTimeline(rows) {
  const svg = $("timeline");
  svg.replaceChildren();
  if (!rows?.length) return;
  const ns = "http://www.w3.org/2000/svg",
    duration = Math.max(10, latest.seconds || 0, rows.at(-1).seconds),
    start = Math.max(
      0,
      duration - (Number($("chartWindow").value) || duration),
    ),
    minimum = Math.min(0, ...rows.map((r) => r.inside)),
    maximum = Math.max(1, ...rows.map((r) => r.inside)),
    x = (t) => 45 + ((Math.max(start, t) - start) / (duration - start)) * 930,
    y = (v) => 155 - ((v - minimum) / (maximum - minimum)) * 130;
  const add = (tag, attrs, text) => {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    svg.append(el);
    return el;
  };
  if (latest.session_id !== chartSession) {
    chartEvents.clear();
    const sid = (chartSession = latest.session_id);
    if (sid && latest.events.length >= 100)
      fetch("/api/site/sessions/" + sid)
        .then((r) => r.json())
        .then((data) => {
          if (chartSession === sid)
            for (const e of data.events || []) chartEvents.set(e.id, e);
        })
        .catch(() => {});
  }
  for (const e of latest.events || []) chartEvents.set(e.id, e);
  $("marks").textContent = [
    latest.coverage?.length ? "Clay · coverage gap" : "",
    latest.adjustments?.length ? "Dashed · correction" : "",
    latest.review_clips ? "Dot · review" : "",
  ]
    .filter(Boolean)
    .join("   ");
  for (const g of latest.coverage || []) {
    const stop = g.end ?? latest.seconds;
    if (stop < start) continue;
    const mark = add("rect", {
      x: x(g.start),
      width: Math.max(3, x(stop) - x(g.start)),
      y: 22,
      height: 135,
      fill: "#99433144",
    });
    const title = add(
      "title",
      {},
      g.kind + " · " + clock(g.start) + " – " + clock(stop),
    );
    mark.append(title);
  }
  for (const a of latest.adjustments || [])
    if (a.seconds >= start) {
      const line = add("line", {
        x1: x(a.seconds),
        x2: x(a.seconds),
        y1: 20,
        y2: 155,
        stroke: "#824736",
        "stroke-dasharray": "5 3",
      });
      line.append(
        add("title", {}, clock(a.seconds) + " · " + a.delta + " · " + a.reason),
      );
    }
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
  for (const row of rows.filter((r) => r.seconds >= start))
    path += `H${x(row.seconds)}V${y(row.inside)}`;
  path += `H${x(duration)}`;
  add("path", {
    d: path,
    fill: "none",
    stroke: "#176740",
    "stroke-width": 2.5,
  });
  if (latest.review_clips)
    for (const e of chartEvents.values()) {
      if (e.seconds < start) continue;
      const name = clock(e.seconds) + " · " + e.direction;
      const link = add("a", {
        href: "/review?session=" + chartSession + "&event=" + e.id,
        target: "_blank",
        rel: "noopener",
        "aria-label": name,
      });
      link.append(
        add("title", {}, name),
        add("circle", {
          cx: x(e.seconds),
          cy: e.direction === "in" ? 15 : 165,
          r: 6,
          fill: "#21533f",
        }),
      );
    }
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
      clock(start + ((duration - start) * i) / 5),
    );
  $("chartCursor").min = Math.floor(start);
  $("chartCursor").max = Math.ceil(duration);
  inspectTime(Number($("chartCursor").value));
}
function inspectTime(seconds) {
  const row = Dashboard.atTime(latest.timeline || [], seconds);
  $("chartReading").textContent =
    `${clock(seconds)} · ${row?.inside ?? 0} inside · ${row?.inflow ?? 0} in · ${row?.outflow ?? 0} out`;
}
$("chartCursor").oninput = (event) => inspectTime(Number(event.target.value));
$("chartWindow").onchange = () => drawTimeline(latest.timeline);
$("timeline").onpointermove = (event) => {
  const r = event.currentTarget.getBoundingClientRect(),
    end = Math.max(10, latest.seconds || 0),
    start = Math.max(0, end - (Number($("chartWindow").value) || end));
  const seconds =
    start +
    Math.max(
      0,
      Math.min(1, (((event.clientX - r.left) / r.width) * 1000 - 45) / 930),
    ) *
      (end - start);
  $("chartCursor").value = Math.round(seconds);
  inspectTime(seconds);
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
    if (!view.source || !view.image.naturalWidth || !w || !h) continue;
    const rect = imageRect(
      w,
      h,
      view.image.naturalWidth,
      view.image.naturalHeight,
    );
    ctx.save();
    ctx.translate(rect.x, rect.y);
    const door = config.doors.find((d) => d.id === view.camera.door_id);
    const gate =
      view.source.gate ||
      (door?.mode === "primary" &&
      (!door.primary_camera || door.primary_camera === view.camera.id)
        ? view.camera
        : null);
    if (gate) {
      DoorGuide.draw(ctx, gate, rect.w, rect.h);
      const recent = latest.counting
        ? latest.events.filter(
            (e) =>
              e.door_id === door.id &&
              latest.seconds - e.seconds - view.camera.latency_ms / 1000 < 1.2,
          )
        : [];
      TrackSmoother.crossings(ctx, [rect.w / 2, 24], recent);
    }
    for (const person of view.motion.at(
      performance.now() / 1000 - view.offset - view.camera.latency_ms / 1000,
    )) {
      const [x1, y1, x2, y2] = person.box,
        x = x1 * rect.w,
        y = y1 * rect.h,
        bw = (x2 - x1) * rect.w,
        bh = (y2 - y1) * rect.h;
      ctx.globalAlpha = person.alpha;
      ctx.strokeStyle = "#d9e2d3";
      ctx.lineWidth = 1;
      TrackSmoother.dot(
        ctx,
        person,
        { ...rect, x: 0, y: 0 },
        view.camera.crop?.[3] ?? 1,
      );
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
    for (const v of views.values()) {
      v.badge.textContent = "Interrupted";
      v.image.removeAttribute("src");
      v.source = null;
      v.sequence = -1;
      v.motion = new TrackSmoother();
    }
    $("connection").textContent = "Interrupted";
    $("adjustCount").disabled = true;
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
  ]) {
    $(name).hidden = kind !== value;
    for (const input of $(name).querySelectorAll("input,select"))
      input.disabled = kind !== value;
  }
}
function openCamera(camera = null) {
  if (!config.doors.length) {
    config.doors.push(defaultDoor());
    renderConfig();
  }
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
  loadUsbDevices();
}
async function loadUsbDevices() {
  $("usbCamera").replaceChildren(element("option", "", "Enter index manually"));
  $("usbCamera").firstElementChild.value = "";
  try {
    const cameras = await api("/api/devices/usb");
    for (const camera of cameras) {
      const option = element("option", "", camera.name);
      option.value = String(camera.index);
      option.dataset.path = camera.path;
      $("usbCamera").append(option);
    }
    const saved = [...$("usbCamera").options].find((o) =>
      cameraEdit.device_path
        ? o.dataset.path === cameraEdit.device_path
        : o.value === String(cameraEdit.device),
    );
    if (saved) $("usbCamera").value = saved.value;
    else if (cameraEdit.device_path) {
      const option = element("option", "", `${cameraEdit.name} (disconnected)`);
      option.value = String(cameraEdit.device);
      option.dataset.path = cameraEdit.device_path;
      $("usbCamera").append(option);
      $("usbCamera").value = option.value;
    }
  } catch {
    /* The numeric device index remains available. */
  }
}
$("usbCamera").onchange = () => {
  if ($("usbCamera").value !== "") {
    $("usbDevice").value = $("usbCamera").value;
    if (/^Camera \d+$/.test($("cameraName").value))
      $("cameraName").value = $("usbCamera").selectedOptions[0].textContent;
  }
};
$("usbDevice").oninput = () => {
  $("usbCamera").value = "";
};
$("discoverCameras").onclick = async () => {
  const button = $("discoverCameras");
  button.disabled = true;
  $("discoveredCameras").textContent = "Searching…";
  try {
    const devices = await api("/api/devices/network", {});
    $("discoveredCameras").replaceChildren();
    if (!devices.length)
      $("discoveredCameras").textContent = "No ONVIF devices found.";
    for (const device of devices) {
      const use = element(
        "button",
        "button secondary",
        `${device.name} · ${device.address}`,
      );
      use.type = "button";
      use.onclick = () => {
        $("cameraName").value = device.name;
        $("streamUrl").placeholder = `Stream URL for ${device.address}`;
        $("streamUrl").focus();
      };
      $("discoveredCameras").append(use);
    }
  } catch (error) {
    formError("cameraError", error);
  } finally {
    button.disabled = false;
  }
};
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
        device:
          $("cameraKind").value === "usb" ? Number($("usbDevice").value) : 0,
        device_path:
          $("cameraKind").value === "usb" && $("usbCamera").value !== ""
            ? $("usbCamera").selectedOptions[0]?.dataset.path || ""
            : "",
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
  $("doorPrimary").disabled = combined;
  for (const input of $("floorFields").querySelectorAll("input"))
    input.disabled = !combined;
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
  floorInputs();
}
$("doorMode").onchange = doorMode;
function drawFloorLine() {
  if (!doorEdit) return;
  const c = $("floorLine"),
    ctx = c.getContext("2d");
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.fillStyle = "#d9e2d3";
  ctx.fillRect(0, 0, c.width, c.height);
  const w = c.clientWidth || c.width,
    h = c.clientHeight || c.height;
  ctx.save();
  ctx.scale(c.width / w, c.height / h);
  DoorGuide.draw(ctx, doorEdit, w, h, true, "#176740");
  ctx.restore();
  $("boxFloor").setAttribute("aria-pressed", String(!!doorEdit.door_box));
  $("floorCoordinates").parentElement.hidden = !!doorEdit.door_box;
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
let floorCoordinatesValid = true;
function floorInputs() {
  floorCoordinatesValid = true;
  for (const input of $("floorCoordinates").querySelectorAll("input"))
    input.value = doorEdit[input.dataset.end][Number(input.dataset.axis)];
}
for (const input of $("floorCoordinates").querySelectorAll("input"))
  input.oninput = () => {
    const inputs = [...$("floorCoordinates").querySelectorAll("input")];
    floorCoordinatesValid = inputs.every(
      (e) =>
        e.value !== "" &&
        Number.isFinite(Number(e.value)) &&
        Number(e.value) >= 0 &&
        Number(e.value) <= 1,
    );
    if (floorCoordinatesValid) {
      for (const item of inputs)
        doorEdit[item.dataset.end][Number(item.dataset.axis)] = Number(
          item.value,
        );
      drawFloorLine();
    }
  };
$("floorLine").onpointerdown = (event) => {
  const r = event.target.getBoundingClientRect(),
    p = [
      (event.clientX - r.left) / r.width,
      (event.clientY - r.top) / r.height,
    ];
  floorDrag = DoorGuide.pick(doorEdit, p, r.width, r.height);
  event.target.setPointerCapture(event.pointerId);
};
$("boxFloor").onclick = () => {
  const r = $("floorLine").getBoundingClientRect();
  doorEdit = DoorGuide.toggle(doorEdit, r.width, r.height);
  floorInputs();
  drawFloorLine();
};
$("floorLine").onpointermove = (event) => {
  if (!floorDrag) return;
  const r = event.target.getBoundingClientRect();
  const p = [
    Math.max(0, Math.min(1, (event.clientX - r.left) / r.width)),
    Math.max(0, Math.min(1, (event.clientY - r.top) / r.height)),
  ];
  doorEdit = DoorGuide.move(floorDrag, p, r.width, r.height) || doorEdit;
  drawFloorLine();
};
$("floorLine").onpointerup = () => {
  floorDrag = null;
  floorInputs();
};
$("floorLine").onpointercancel = () => {
  floorDrag = null;
};
$("reverseFloor").onclick = () => {
  doorEdit.reverse = !doorEdit.reverse;
  drawFloorLine();
};
$("doorForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    if ($("doorMode").value === "fused" && !floorCoordinatesValid)
      throw new Error("Enter line coordinates between 0 and 1.");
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
  calibration.drag = null;
  $("boxCalibration").hidden = mode !== "line";
  $("calibrationCoordinates").parentElement.hidden = false;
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
  coordinateInputs();
  drawCalibration();
}
function coordinateInputs() {
  calibration.coordinatesValid = true;
  const container = $("calibrationCoordinates"),
    count = calibration.mode === "floor" ? 4 : 2;
  container.replaceChildren();
  for (let i = 0; i < count; i++)
    for (let axis = 0; axis < 2; axis++) {
      const label = element(
          "label",
          "field",
          `Point ${i + 1} ${axis ? "Y" : "X"}`,
        ),
        input = element("input");
      input.type = "number";
      input.min = 0;
      input.max = 1;
      input.step = "0.001";
      input.value = calibration.points[i]?.[axis] ?? "";
      input.dataset.point = i;
      input.dataset.axis = axis;
      input.oninput = () => {
        const inputs = [...container.querySelectorAll("input")];
        calibration.coordinatesValid = inputs.every(
          (e) =>
            e.value !== "" &&
            Number.isFinite(Number(e.value)) &&
            Number(e.value) >= 0 &&
            Number(e.value) <= 1,
        );
        if (calibration.coordinatesValid) {
          calibration.points = Array.from({ length: count }, (_, j) =>
            inputs
              .filter((e) => Number(e.dataset.point) === j)
              .map((e) => Number(e.value)),
          );
          drawCalibration();
          formError("calibrationError");
        }
      };
      label.append(input);
      container.append(label);
    }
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
function calGuide() {
  const [line_start, line_end] = calibration.points;
  return {
    line_start,
    line_end,
    reverse: calibration.camera.reverse,
    door_box: calibration.camera.door_box || null,
  };
}
function applyCalGuide(g) {
  if (!g) return;
  Object.assign(calibration.camera, g);
  calibration.points = [g.line_start, g.line_end];
  drawCalibration();
}
$("boxCalibration").onclick = () => {
  const r = calibrationRect();
  applyCalGuide(DoorGuide.toggle(calGuide(), r.w, r.h));
  coordinateInputs();
};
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
    const g = calGuide();
    DoorGuide.draw(ctx, g, r.w, r.h, true);
    $("calibrationHint").textContent = DoorGuide.hint(g);
    $("boxCalibration").setAttribute("aria-pressed", String(!!g.door_box));
    $("calibrationCoordinates").parentElement.hidden = !!g.door_box;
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
  if (configSaving) return;
  const p = calibrationPoint(event),
    limit = calibration.mode === "floor" ? 4 : 2;
  if (calibration.mode === "line") {
    const r = calibrationRect();
    calibration.drag = DoorGuide.pick(calGuide(), p, r.w, r.h);
    event.target.setPointerCapture(event.pointerId);
    return;
  }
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
  if (calibration?.drag == null) return;
  if (calibration.mode === "line") {
    const r = calibrationRect();
    applyCalGuide(
      DoorGuide.move(calibration.drag, calibrationPoint(event), r.w, r.h),
    );
    return;
  }
  calibration.points[calibration.drag] = calibrationPoint(event);
  drawCalibration();
};
$("calibrationCanvas").onpointercancel = $("calibrationCanvas").onpointerup =
  () => {
    if (calibration) {
      calibration.drag = null;
      coordinateInputs();
    }
  };
for (const [key, mode] of [
  ["calLine", "line"],
  ["calFloor", "floor"],
  ["calCrop", "crop"],
])
  $(key).onclick = () => setCalibrationMode(mode);
$("resetCalibration").onclick = () => {
  if (calibration.mode === "line") calibration.camera.door_box = null;
  calibration.points =
    calibration.mode === "line"
      ? [
          [0.15, 0.6],
          [0.85, 0.6],
        ]
      : [];
  coordinateInputs();
  drawCalibration();
};
$("reverseCalibration").onclick = () => {
  calibration.camera.reverse = !calibration.camera.reverse;
  drawCalibration();
};
$("saveCalibration").onclick = async () => {
  try {
    if (calibration.coordinatesValid === false)
      throw new Error("Enter coordinates between 0 and 1.");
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
      camera.door_box = calibration.camera.door_box || null;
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
  $("reviewClips").checked = services.clips === true;
  $("clipLimit").value = services.clip_limit_mb || 1024;
  formError("settingsError");
  $("siteSettings").showModal();
};
$("siteSettingsForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const draft = clone(config);
    draft.tracking.model = $("siteModel").value;
    draft.target_fps = Number($("siteFps").value);
    draft.device = $("siteDevice").value;
    await saveConfig(draft);
    services = await api(
      "/api/services/settings",
      {
        clips: $("reviewClips").checked,
        clip_limit_mb: Number($("clipLimit").value),
      },
      "PUT",
    );
    $("siteSettings").close();
  } catch (error) {
    formError("settingsError", error);
  } finally {
    button.disabled = false;
  }
};
$("addCamera").onclick = () => openCamera();
async function loadServices() {
  services = await api("/api/services");
  const selected = $("servicePreset").value;
  $("servicePreset").replaceChildren(element("option", "", "Custom count"));
  $("servicePreset").firstElementChild.value = "";
  for (const preset of services.presets) {
    const option = element("option", "", `${preset.name} · ${preset.time}`);
    option.value = preset.id;
    $("servicePreset").append(option);
  }
  $("servicePreset").value = selected;
}
$("servicePreset").onchange = async () => {
  const preset = services.presets.find(
    (p) => p.id === $("servicePreset").value,
  );
  if (!preset) return;
  try {
    const draft = clone(config);
    for (const camera of draft.cameras)
      camera.enabled = preset.cameras.includes(camera.id);
    for (const door of draft.doors) {
      const enabled = draft.cameras.filter(
        (c) => c.enabled && c.door_id === door.id,
      );
      if (!enabled.length)
        throw new Error(`Choose an enabled camera for ${door.name}.`);
      if (!enabled.some((c) => c.id === door.primary_camera))
        door.primary_camera = enabled[0].id;
    }
    await saveConfig(draft);
    $("countName").value = preset.name;
    $("scheduled").value = preset.time;
  } catch (error) {
    notice(error.message, true);
  }
};
$("savePreset").onclick = () => {
  $("presetName").value = $("countName").value;
  formError("presetError");
  $("presetDialog").showModal();
};
$("presetForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    await api("/api/services/presets", {
      name: $("presetName").value,
      time: $("presetTime").value,
      initial_inside: 0,
      cameras: config.cameras.filter((c) => c.enabled).map((c) => c.id),
    });
    await loadServices();
    $("presetDialog").close();
  } catch (error) {
    formError("presetError", error);
  } finally {
    button.disabled = false;
  }
};
$("setup").onclick = () => {
  formError("setupError");
  $("setupDialog").showModal();
};
$("setupAdd").onclick = () => openCamera();
$("setupConnect").onclick = async () => {
  $("setupConnect").disabled = true;
  try {
    await api("/api/site/start", {});
    formError("setupError");
  } catch (error) {
    formError("setupError", error);
  } finally {
    if (latest.cameras) applyState(latest);
  }
};
$("setupCalibrate").onclick = () => {
  const camera = config.cameras.find((c) => c.id === $("setupCamera").value);
  if (camera) openCalibration(camera);
};
$("setupTest").onclick = async () => {
  if (starting) return;
  starting = true;
  $("servicePreset").value = "";
  if (latest.cameras) applyState(latest);
  try {
    walkDoor = config.cameras.find(
      (c) => c.id === $("setupCamera").value,
    ).door_id;
    const result = await api("/api/site/count/start", {
      name: "Setup test",
      test: true,
      initial_inside: 0,
    });
    walkSession = result.session_id;
    setupTesting = true;
  } catch (error) {
    formError("setupError", error);
  } finally {
    starting = false;
    if (latest.cameras) applyState(latest);
  }
};
async function finishSetup() {
  try {
    await api("/api/site/count/stop", {});
    setupTesting = false;
    return true;
  } catch (error) {
    formError("setupError", error);
    return false;
  }
}
$("setupFinish").onclick = finishSetup;
$("setupDialog").addEventListener("cancel", (event) => {
  if (setupTesting && latest.counting) {
    event.preventDefault();
    finishSetup().then((done) => {
      if (done) $("setupDialog").close();
    });
  }
});
$("setupDialog").addEventListener("close", () => {
  setupTesting = false;
});
for (const key of ["countName"])
  $(key).addEventListener("input", () => {
    $("servicePreset").value = "";
  });
let syncImages = [],
  syncGeneration = 0;
function syncCards() {
  syncGeneration++;
  for (const url of syncImages) URL.revokeObjectURL(url);
  syncImages = [];
  $("syncCameras").replaceChildren();
  for (const camera of config.cameras.filter(
    (c) => c.enabled && c.door_id === $("syncDoor").value,
  )) {
    const card = element("div"),
      name = element("h3", "", camera.name),
      image = element("img"),
      label = element("label", "field", "Stream delay (ms)"),
      input = element("input");
    image.alt = camera.name;
    image.src = `/api/site/cameras/${camera.id}/frame`;
    image.dataset.camera = camera.id;
    input.type = "number";
    input.min = 0;
    input.max = 5000;
    input.step = 10;
    input.value = camera.latency_ms;
    input.dataset.camera = camera.id;
    label.append(input);
    card.append(name, image, label);
    $("syncCameras").append(card);
  }
}
$("syncViews").onclick = () => {
  $("syncDoor").replaceChildren(
    ...config.doors.map((d) => {
      const e = element("option", "", d.name);
      e.value = d.id;
      return e;
    }),
  );
  formError("syncError");
  syncCards();
  $("syncDialog").showModal();
};
$("syncDoor").onchange = syncCards;
$("syncDialog").addEventListener("close", () => {
  syncGeneration++;
  for (const url of syncImages) URL.revokeObjectURL(url);
  syncImages = [];
});
$("freezeViews").onclick = async () => {
  const button = $("freezeViews");
  const generation = ++syncGeneration;
  button.disabled = true;
  try {
    const inputs = [...$("syncCameras").querySelectorAll("input")],
      state = await api("/api/site/state"),
      delay = Math.max(0, ...inputs.map((e) => Number(e.value))),
      reference = state.server_time - delay / 1000 - 0.4;
    const results = await Promise.allSettled(
      inputs.map(async (input) => {
        const camera = config.cameras.find(
            (c) => c.id === input.dataset.camera,
          ),
          at = reference + (Number(input.value) - camera.latency_ms) / 1000;
        const response = await fetch(
          `/api/site/cameras/${camera.id}/frame?at=${at}`,
        );
        if (!response.ok)
          throw new Error("Frames unavailable. Freeze the views again.");
        return {
          camera: camera.id,
          url: URL.createObjectURL(await response.blob()),
        };
      }),
    );
    const loaded = results
      .filter((result) => result.status === "fulfilled")
      .map((result) => result.value);
    if (
      generation !== syncGeneration ||
      !$("syncDialog").open ||
      results.some((result) => result.status === "rejected")
    ) {
      for (const value of loaded) URL.revokeObjectURL(value.url);
      if (generation !== syncGeneration || !$("syncDialog").open) return;
      throw new Error("Frames unavailable. Freeze the views again.");
    }
    for (const url of syncImages) URL.revokeObjectURL(url);
    syncImages = loaded.map((e) => e.url);
    for (const value of loaded)
      $("syncCameras").querySelector(`img[data-camera="${value.camera}"]`).src =
        value.url;
    formError("syncError");
  } catch (error) {
    if (generation === syncGeneration && $("syncDialog").open)
      formError("syncError", error);
  } finally {
    button.disabled = false;
  }
};
$("saveDelays").onclick = async () => {
  try {
    const draft = clone(config);
    for (const input of $("syncCameras").querySelectorAll("input"))
      draft.cameras.find((c) => c.id === input.dataset.camera).latency_ms =
        Number(input.value);
    await saveConfig(draft);
    $("syncDialog").close();
  } catch (error) {
    formError("syncError", error);
  }
};
let correctionId, correctionBase, correctionSession;
$("adjustDelta").oninput = () => {
  const value = $("adjustDelta").value,
    change = Number(value) - correctionBase;
  $("difference").textContent =
    value === ""
      ? ""
      : correctionBase +
        " → " +
        value +
        " (" +
        (change > 0 ? "+" : "") +
        change +
        ")";
};
$("adjustCount").onclick = () => {
  correctionId = crypto.randomUUID();
  correctionBase = latest.inside;
  correctionSession = latest.session_id;
  $("adjustDelta").value = "";
  $("difference").textContent = correctionBase + " estimated";
  $("adjustReason").value = "";
  formError("adjustError");
  $("adjustDialog").showModal();
};
$("adjustForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    await api("/api/site/count/adjust", {
      id: correctionId,
      delta: Number($("adjustDelta").value) - correctionBase,
      headcount: Number($("adjustDelta").value),
      session_id: correctionSession,
      reason: $("adjustReason").value,
    });
    $("adjustDialog").close();
  } catch (error) {
    formError("adjustError", error);
  } finally {
    button.disabled = false;
  }
};
$("operatorMode").onclick = () => {
  display.operator = !display.operator;
  saveDisplay();
};
$("showLabels").onchange = (event) => {
  display.labels = event.target.checked;
  saveDisplay();
};
$("leaveFocus").onclick = () => {
  display.focused = null;
  saveDisplay();
};
$("resetLayout").onclick = () => {
  display.order = [];
  display.focused = null;
  saveDisplay();
};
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
$("start").onclick = () => {
  $("baseline").value = "";
  $("startInfo").textContent =
    ($("testCount").checked ? "Test" : "Service") +
    " · " +
    $("countName").value +
    " · " +
    $("today").textContent.split(" · ").at(-1);
  $("startDialog").showModal();
};
$("empty").onclick = () => {
  $("baseline").value = 0;
};
$("beginForm").onsubmit = async (event) => {
  event.preventDefault();
  $("startDialog").close();
  if (starting) return;
  starting = true;
  const button = $("start");
  button.disabled = true;
  if (latest.cameras) applyState(latest);
  try {
    await api("/api/site/count/start", {
      name: $("countName").value,
      test: $("testCount").checked,
      scheduled_at: $("scheduled").value
        ? new Date(
            new Date().setHours(
              ...$("scheduled").value.split(":").map(Number),
              0,
              0,
            ),
          ).toISOString()
        : null,
      initial_inside: Number($("baseline").value),
    });
    notice();
  } catch (error) {
    notice(error.message, true);
  } finally {
    starting = false;
    if (latest.cameras) applyState(latest);
  }
};
$("history").onclick = () => {
  location.href = "/reports";
};
for (const button of document.querySelectorAll("[data-close]"))
  button.onclick = async () => {
    if (
      button.dataset.close === "setupDialog" &&
      setupTesting &&
      latest.counting &&
      !(await finishSetup())
    )
      return;
    $(button.dataset.close).close();
  };
for (const list of document.querySelectorAll('[role="tablist"]')) {
  const tabs = [...list.querySelectorAll('[role="tab"]')];
  const refresh = () =>
    tabs.forEach(
      (tab) =>
        (tab.tabIndex = tab.getAttribute("aria-selected") === "true" ? 0 : -1),
    );
  refresh();
  list.addEventListener("click", refresh);
  list.addEventListener("keydown", (event) => {
    const index = tabs.indexOf(document.activeElement);
    if (index < 0) return;
    let next;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft")
      next = (index + tabs.length - 1) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else return;
    event.preventDefault();
    tabs[next].click();
    tabs[next].focus();
    refresh();
  });
}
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
  loadServices().catch(() => {});
} catch (error) {
  notice(error.message, true);
}
