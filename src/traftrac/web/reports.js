const $ = (id) => document.getElementById(id);
const selected = new Set();
let all = [],
  compared = [],
  request = 0,
  timer;
function el(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function api(url) {
  const r = await fetch(url),
    data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Request failed.");
  return data;
}
function compareButton() {
  $("previewButton").disabled = !selected.size;
  $("compare").disabled = !selected.size;
  $("compare").textContent = selected.size
    ? `Compare ${selected.size} counts`
    : "Compare selected";
}
async function load() {
  const sequence = ++request;
  const query = new URLSearchParams({
    q: $("search").value,
    start: $("from").value,
    end: $("to").value,
    kind: $("kind").value,
    door: $("door").value,
  });
  $("message").textContent = "Loading…";
  try {
    const rows = (await api(`/api/history?${query}`)).filter(
      (r) => $("tests").checked || !r.is_test,
    );
    if (sequence !== request) return;
    if (!$("tests").checked) {
      for (const r of all) if (r.is_test) selected.delete(r.key);
      if (compared.some((r) => r.is_test)) $("comparison").hidden = true;
      compareButton();
    }
    $("rows").replaceChildren();
    for (const row of rows) {
      const tr = el("tr"),
        cell = el("td"),
        checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.checked = selected.has(row.key);
      checkbox.setAttribute("aria-label", `Compare ${row.name}`);
      checkbox.onchange = () => {
        if (checkbox.checked && selected.size >= 6) {
          checkbox.checked = false;
          $("message").textContent = "Choose up to six counts.";
          return;
        }
        checkbox.checked ? selected.add(row.key) : selected.delete(row.key);
        compareButton();
      };
      cell.append(checkbox);
      tr.append(cell);
      for (const value of [
        (row.is_test ? "Test · " : "") + row.name,
        new Date(row.started_at).toLocaleString(),
        row.inflow,
        row.outflow,
        row.peak,
        row.status + (row.needs_check ? " · Headcount unchecked" : ""),
      ])
        tr.append(el("td", value));
      const links = el("td"),
        report = el("a", "Report");
      report.href = row.report_url;
      report.target = "_blank";
      report.rel = "noopener";
      links.append(report);
      if (row.replay_url) {
        const replay = el("a", "Replay");
        replay.href = row.replay_url;
        links.append(document.createTextNode(" · "), replay);
      }
      if (row.kind === "site") {
        const csv = el("a", "Download");
        csv.href = `/api/site/sessions/${row.id}/bundle.zip`;
        links.append(document.createTextNode(" · "), csv);
      }
      if (row.kind === "site") {
        const review = el("a", "Review");
        review.href = `/review?session=${row.id}`;
        links.append(document.createTextNode(" · "), review);
      }
      tr.append(links);
      $("rows").append(tr);
    }
    $("message").textContent = rows.length
      ? `${rows.length} counts`
      : "No counts match these filters.";
  } catch (error) {
    if (sequence === request) $("message").textContent = error.message;
  }
}
function draw() {
  const svg = $("comparisonChart");
  svg.replaceChildren();
  $("legend").replaceChildren();
  $("doorComparison").replaceChildren();
  const measure = $("measure").value,
    occupancy = measure === "inside",
    offsets = compared.map((s) =>
      s.scheduled_at
        ? (Date.parse(s.started_at) - Date.parse(s.scheduled_at)) / 1000
        : 0,
    ),
    start = Math.min(0, ...offsets),
    end = Math.max(1, ...compared.map((s, i) => offsets[i] + s.duration)),
    duration = end - start;
  const series = compared.map((s, i) => {
    const offset = offsets[i];
    if (occupancy)
      return s.timeline.map((r) => ({ ...r, seconds: r.seconds + offset }));
    const bins = new Map();
    function bin(t) {
      const k = Math.floor(t / 300) * 300;
      if (!bins.has(k))
        bins.set(k, { seconds: Math.max(offset, k), inflow: 0, outflow: 0 });
      return bins.get(k);
    }
    for (
      let t = Math.floor(offset / 300) * 300;
      t <= offset + s.duration;
      t += 300
    )
      bin(t);
    for (const e of s.events)
      bin(e.seconds + offset)[e.direction === "in" ? "inflow" : "outflow"]++;
    return [...bins.values()];
  });
  const maximum = Math.max(1, ...series.flat().map((r) => r[measure])),
    minimum = Math.min(0, ...series.flat().map((r) => r[measure]));
  const x = (t) => 50 + ((t - start) / duration) * 910,
    y = (v) => 210 - ((v - minimum) / (maximum - minimum)) * 185,
    ns = "http://www.w3.org/2000/svg";
  function add(tag, attrs, text) {
    const e = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attrs))
      e.setAttribute(key, value);
    if (text !== undefined) e.textContent = text;
    svg.append(e);
    return e;
  }
  for (let i = 0; i < 5; i++) {
    const t = start + (duration * i) / 4;
    add(
      "text",
      { x: x(t), y: 245, "text-anchor": "middle" },
      (t / 60).toFixed(1),
    );
    const v = minimum + ((maximum - minimum) * i) / 4;
    add(
      "text",
      { x: 35, y: y(v) + 4, "text-anchor": "end" },
      Number.isInteger(v) ? v : v.toFixed(1),
    );
    add("line", { x1: 50, x2: 960, y1: y(v), y2: y(v), stroke: "#17221b18" });
  }
  add("line", {
    x1: x(0),
    x2: x(0),
    y1: 22,
    y2: 210,
    stroke: "#526156",
    "stroke-dasharray": "5 3",
  });
  const colors = [
    "#176740",
    "#9b3c2d",
    "#35639b",
    "#815190",
    "#8a6418",
    "#245e66",
  ];
  compared.forEach((session, i) => {
    const rows = series[i];
    if (!rows.length) return;
    let path = `M${x(offsets[i])} ${y(rows[0][measure])}`;
    for (const r of rows) path += `H${x(r.seconds)}V${y(r[measure])}`;
    path += `H${x(offsets[i] + session.duration)}`;
    const p = add("path", {
      d: path,
      fill: "none",
      stroke: colors[i],
      "stroke-width": 2.5,
      "stroke-dasharray": i % 2 ? "7 3" : "none",
    });
    const title = document.createElementNS(ns, "title");
    title.textContent = session.name;
    p.append(title);
    const label = el(
      "span",
      `${session.is_test ? "Test · " : ""}${session.name} · ${new Date(session.started_at).toLocaleDateString()}${session.scheduled_at ? "" : " · count start"}${session.needs_check ? " · unchecked" : ""} · peak ${session.peak} · ${session.inflow} in · ${session.outflow} out`,
    );
    label.style.borderLeft = `4px solid ${colors[i]}`;
    $("legend").append(label);
    if (session.doors.length) {
      const heading = el("h3", session.name),
        table = el("table"),
        head = el("tr");
      for (const text of ["Door", "In", "Out"]) head.append(el("th", text));
      table.append(head);
      for (const door of session.doors) {
        const tr = el("tr");
        for (const v of [door.name, door.inflow, door.outflow])
          tr.append(el("td", v));
        table.append(tr);
      }
      $("doorComparison").append(heading, table);
    }
  });
}
$("compare").onclick = async () => {
  try {
    compared = await api(
      `/api/reports/compare?ids=${encodeURIComponent([...selected].join(","))}`,
    );
    $("comparison").hidden = false;
    draw();
    $("comparison").scrollIntoView({
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "auto"
        : "smooth",
      block: "start",
    });
  } catch (error) {
    $("message").textContent = error.message;
  }
};
$("measure").onchange = draw;
$("filters").onsubmit = (e) => {
  e.preventDefault();
  load();
};
$("filters").oninput = () => {
  clearTimeout(timer);
  timer = setTimeout(load, 250);
};
$("filters").onreset = () => {
  selected.clear();
  compareButton();
  setTimeout(load, 0);
};
$("message").textContent = "Loading…";
try {
  all = await api("/api/history");
  const doors = new Map(all.flatMap((r) => r.doors).map((d) => [d.id, d.name]));
  for (const [id, name] of doors) {
    const option = el("option", name);
    option.value = id;
    $("door").append(option);
  }
  await load();
} catch (error) {
  $("message").textContent = error.message;
}
let exportTimer;
const columns = [
  "Service",
  "Start",
  "Type",
  "Door",
  "In",
  "Out",
  "Building peak",
  "Building end",
  "Headcount check",
];
for (const name of columns) {
  const label = el("label"),
    box = el("input");
  box.type = "checkbox";
  box.checked = true;
  label.append(box, " " + name + " ");
  $("fields").append(label);
}
let matrix = [],
  exportRows = [];
function preview() {
  const door = $("exportDoor").value;
  const active = Array.from(
    $("fields").querySelectorAll("input"),
    (b) => b.checked,
  );
  matrix = [columns];
  for (const s of exportRows) {
    for (const d of s.doors.length ? s.doors : [{ ...s, name: "Video" }]) {
      if (door && d.id !== door) continue;
      matrix.push([
        s.name,
        s.started_at,
        s.is_test ? "Test" : "Service",
        d.name,
        d.inflow,
        d.outflow,
        s.peak,
        s.inside,
        s.needs_check ? "Due" : "—",
      ]);
    }
  }
  matrix = matrix.map((r) => r.filter((_, i) => active[i]));
  $("sample").replaceChildren(
    ...matrix.slice(0, 11).map((r, i) => {
      const tr = el("tr");
      tr.append(...r.map((v) => el(i ? "td" : "th", v)));
      return tr;
    }),
  );
  $("included").textContent =
    exportRows.map((r) => (r.is_test ? "Test · " : "") + r.name).join(", ") +
    " · " +
    (matrix.length - 1) +
    (matrix.length === 2 ? " row" : " rows") +
    (matrix.length > 11 ? " · First 10 shown" : "");
  $("download").disabled =
    matrix.length < 2 || !matrix[0].length || !$("filename").value.trim();
}
$("previewButton").onclick = async () => {
  try {
    exportRows = await api(
      "/api/reports/compare?ids=" + encodeURIComponent([...selected].join(",")),
    );
    $("exportDoor").replaceChildren(new Option("All doors", ""));
    for (const [id, name] of new Map(
      exportRows.flatMap((s) => s.doors.map((d) => [d.id, d.name])),
    ))
      $("exportDoor").add(new Option(name, id));
    $("exportDoor").value = $("door").value;
    preview();
    $("preview").showModal();
  } catch (e) {
    $("message").textContent = e.message;
  }
};
$("preview").oninput = preview;
$("download").onclick = () => {
  const escape = (v) =>
    '"' +
    ((typeof v === "string" && /^\s*[=+@-]/.test(v) ? "'" : "") + v).replaceAll(
      '"',
      '""',
    ) +
    '"';
  const url = URL.createObjectURL(
    new Blob(
      ["\uFEFF" + matrix.map((r) => r.map(escape).join(",")).join("\r\n")],
      { type: "text/csv;charset=utf-8" },
    ),
  );
  const a = el("a");
  a.href = url;
  a.download =
    $("filename")
      .value.replace(/\.csv$/i, "")
      .replace(/[^\w .-]/g, "_") + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  $("preview").close();
};
$("kind").onchange = () => {
  if ($("kind").value === "video") $("tests").checked = true;
  load();
};
async function mutate(url, body, method = "POST") {
  const r = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
    data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Request failed.");
  return data;
}
async function exportRuns() {
  try {
    const runs = await api("/api/report-exports");
    $("exportRuns").replaceChildren();
    for (const run of runs.slice(0, 10)) {
      const row = el("div");
      row.append(
        el("p", `${new Date(run.started_at).toLocaleString()} · ${run.status}`),
      );
      for (const file of run.files) {
        const link = el("a", file.name);
        link.href = `/api/report-exports/${run.id}/${file.file}`;
        row.append(link);
      }
      if (run.error) row.append(el("p", run.error));
      $("exportRuns").append(row);
    }
  } catch (error) {
    $("exportMessage").textContent = error.message;
  }
}
$("exports").onclick = async () => {
  $("exportsDialog").showModal();
  $("exportMessage").textContent = "";
  try {
    const settings = await api("/api/services"),
      s = settings.exports;
    $("scheduledExports").checked = s.enabled;
    $("exportTime").value = s.time;
    $("exportHours").value = s.hours;
    for (const input of document.querySelectorAll(".export-days input"))
      input.checked = s.days.includes(Number(input.value));
    await exportRuns();
    clearInterval(exportTimer);
    exportTimer = setInterval(exportRuns, 3000);
  } catch (error) {
    $("exportMessage").textContent = error.message;
  }
};
$("closeExports").onclick = () => $("exportsDialog").close();
$("exportsDialog").addEventListener("close", () => clearInterval(exportTimer));
$("exportsForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    await mutate(
      "/api/services/settings",
      {
        exports: {
          enabled: $("scheduledExports").checked,
          time: $("exportTime").value,
          hours: Number($("exportHours").value),
          days: [
            ...document.querySelectorAll(".export-days input:checked"),
          ].map((e) => Number(e.value)),
        },
      },
      "PUT",
    );
    $("exportMessage").textContent = "Schedule saved.";
  } catch (error) {
    $("exportMessage").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$("exportNow").onclick = async () => {
  const button = $("exportNow");
  button.disabled = true;
  try {
    await mutate("/api/report-exports/run", {});
    $("exportMessage").textContent = "Export started.";
    await exportRuns();
  } catch (error) {
    $("exportMessage").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
window.addEventListener("pagehide", () => clearInterval(exportTimer));
