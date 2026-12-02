/* Pure helpers shared by the dashboard and its regression checks. */
(function (root) {
  const defaults = { order: [], focused: null, labels: true, operator: false };
  function preferences(value) {
    return {
      order: Array.isArray(value?.order)
        ? [...new Set(value.order.filter((x) => typeof x === "string"))]
        : [],
      focused: typeof value?.focused === "string" ? value.focused : null,
      labels: value?.labels !== false,
      operator: value?.operator === true,
    };
  }
  function ordered(items, ids) {
    const positions = new Map(ids.map((id, i) => [id, i]));
    return [...items].sort(
      (a, b) =>
        (positions.get(a.id) ?? Infinity) - (positions.get(b.id) ?? Infinity),
    );
  }
  function atTime(rows, seconds) {
    let lo = 0,
      hi = rows.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (rows[mid].seconds <= seconds) lo = mid + 1;
      else hi = mid;
    }
    return rows[Math.max(0, lo - 1)];
  }
  function health(camera, running) {
    if (!running) return { level: "idle", text: "Disconnected" };
    if (camera.status === "ended")
      return { level: "idle", text: "Playback finished" };
    if (camera.status !== "online")
      return {
        level: "error",
        text: camera.status === "connecting" ? "Connecting" : "Offline",
      };
    if (camera.age_ms > 1500) return { level: "error", text: "Frames delayed" };
    if (camera.tracking_fps > 0 && camera.tracking_fps < 5)
      return { level: "warning", text: "Slow tracking" };
    return { level: "good", text: "Online" };
  }
  const api = { defaults, preferences, ordered, atTime, health };
  if (typeof module !== "undefined") module.exports = api;
  else root.Dashboard = api;
})(globalThis);
