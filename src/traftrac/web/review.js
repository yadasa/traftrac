const $ = (id) => document.getElementById(id),
  params = new URLSearchParams(location.search),
  session = params.get("session");
let data,
  videos = [],
  playing = false,
  started = 0,
  cursor = 0,
  frame;
function el(tag, text) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  return e;
}
function pause() {
  playing = false;
  for (const v of videos) v.video.pause();
  $("playTogether").textContent = "Play together";
}
function position(seconds) {
  $("clipTime").value = seconds;
  $("clipClock").textContent = `${seconds.toFixed(3)} s`;
  for (const view of videos) {
    const t = seconds - view.start_offset,
      inside = t >= 0 && t <= view.duration;
    if (
      Math.abs(
        view.video.currentTime - Math.max(0, Math.min(view.duration, t)),
      ) > (playing ? 0.12 : 0.0001)
    )
      view.video.currentTime = Math.max(0, Math.min(view.duration, t));
    view.video.playbackRate = Number($("speed").value);
    if (playing && inside && view.video.paused)
      view.video.play().catch(() => pause());
    if (!inside) view.video.pause();
    view.status.textContent = !inside
      ? "Outside this clip"
      : view.statusKind === "partial"
        ? "Partial clip"
        : "";
    view.status.hidden = !view.status.textContent;
  }
}
function select() {
  pause();
  $("clipViews").replaceChildren();
  videos = [];
  const event = data.events.find((e) => e.id === $("crossing").value),
    clip = data.clips.find((c) => c.event_id === event?.id);
  if (!clip) {
    $("message").textContent = data.enabled
      ? "No clip is available yet. Refresh to check again."
      : "Review clips were off for this count.";
    $("playback").hidden = true;
    return;
  }
  for (const source of clip.cameras) {
    const card = el("article"),
      camera = data.cameras.find((c) => c.id === source.id);
    card.append(el("h2", camera?.name || source.id));
    if (!source.file) card.append(el("p", `Clip ${source.status}`));
    else {
      const video = el("video"),
        status = el("p");
      video.controls = true;
      video.playsInline = true;
      video.preload = "metadata";
      video.src = `/api/site/clips/${session}/${event.id}/${source.id}.mp4`;
      video.setAttribute("aria-label", `Review ${camera?.name || source.id}`);
      card.append(video, status);
      videos.push({ ...source, video, status, statusKind: source.status });
      video.addEventListener("pointerdown", () => {
        if (playing) pause();
      });
    }
    $("clipViews").append(card);
  }
  $("message").textContent = "";
  $("playback").hidden = !videos.length;
  if (videos.length) {
    $("clipTime").min = Math.min(...videos.map((v) => v.start_offset));
    $("clipTime").max = Math.max(
      ...videos.map((v) => v.start_offset + v.duration),
    );
    cursor = Number($("clipTime").min);
    for (const v of videos) v.video.onloadedmetadata = () => position(cursor);
    position(cursor);
  }
}
async function load() {
  if (!/^[a-f0-9]{32}$/.test(session || "")) {
    $("message").textContent = "Choose a count from History.";
    return;
  }
  try {
    const response = await fetch(`/api/site/sessions/${session}/clips`);
    data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Count unavailable.");
    const previous = $("accuracyDoor").value;
    $("accuracyDoor").replaceChildren(
      ...data.doors.map((d) => new Option(d.name, d.id)),
    );
    if (previous) $("accuracyDoor").value = previous;
    const selected = $("crossing").value || params.get("event");
    $("crossing").replaceChildren(
      ...data.events.map((e) => {
        const option = el(
          "option",
          `${data.doors.find((d) => d.id === e.door_id)?.name} · ${e.seconds.toFixed(2)} s · ${e.direction === "in" ? "In" : "Out"}`,
        );
        option.value = e.id;
        return option;
      }),
    );
    if (data.events.some((e) => e.id === selected))
      $("crossing").value = selected;
    if (!data.events.length) {
      $("message").textContent = "No crossings in this count.";
      return;
    }
    select();
  } catch (error) {
    $("message").textContent = error.message;
  }
}
$("accuracyForm").oninput = () => {
  $("score").textContent = "";
};
$("accuracyForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const manual = $("tally")
      .value.trim()
      .split(/\r?\n/)
      .filter(Boolean)
      .map((line) => {
        const cells = line
          .trim()
          .toLowerCase()
          .split(/\s*,\s*/);
        if (
          cells.length !== 2 ||
          !cells[0] ||
          !Number.isFinite(Number(cells[0]))
        )
          throw Error("Use one time and direction per line.");
        return { seconds: Number(cells[0]), direction: cells[1] };
      });
    const r = await fetch("/api/site/sessions/" + session + "/accuracy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ door_id: $("accuracyDoor").value, manual }),
    });
    const s = await r.json();
    if (!r.ok) throw Error(s.detail);
    const pair = (n) => n.in + " in / " + n.out + " out";
    $("score").textContent =
      "Matched " +
      pair(s.matched) +
      " · Missed " +
      pair(s.missed) +
      " · Extra " +
      pair(s.extra) +
      " · Largest difference " +
      s.max_absolute_occupancy_error +
      " · Final drift " +
      s.final_drift;
  } catch (e) {
    $("score").textContent = e.message;
  }
};
$("crossing").onchange = select;
$("refresh").onclick = load;
$("clipTime").oninput = () => {
  pause();
  cursor = Number($("clipTime").value);
  position(cursor);
};
$("playTogether").onclick = () => {
  if (playing) {
    pause();
    return;
  }
  cursor = Number($("clipTime").value);
  if (cursor >= Number($("clipTime").max)) cursor = Number($("clipTime").min);
  playing = true;
  started = performance.now();
  $("playTogether").textContent = "Pause";
  position(cursor);
};
$("speed").onchange = () => {
  cursor = Number($("clipTime").value);
  started = performance.now();
  position(cursor);
};
for (const [id, d] of [
  ["backFrame", -1],
  ["nextFrame", 1],
]) {
  $(id).onclick = () => {
    pause();
    const t = Number($("clipTime").value);
    const times = videos
      .flatMap((v) => (v.timestamps || []).map((s) => s + v.start_offset))
      .filter((s) => d * (s - t) > 0.0005);
    cursor = times.length
      ? d > 0
        ? Math.min(...times)
        : Math.max(...times)
      : Math.max(
          Number($("clipTime").min),
          Math.min(Number($("clipTime").max), t + d / 15),
        );
    position(cursor + 0.00001);
  };
}
function tick(now) {
  if (playing) {
    const seconds =
      cursor + (Number($("speed").value) * (now - started)) / 1000;
    position(Math.min(seconds, Number($("clipTime").max)));
    if (seconds >= Number($("clipTime").max)) pause();
  }
  frame = requestAnimationFrame(tick);
}
window.addEventListener("pagehide", () => {
  pause();
  cancelAnimationFrame(frame);
});
load();
frame = requestAnimationFrame(tick);
