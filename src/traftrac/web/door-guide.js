/* Geometry is stored in image fractions; the arrow is perpendicular in display pixels. */
const DoorGuide = (() => {
  const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
  const mid = (g) => g.line_start.map((x, i) => (x + g.line_end[i]) / 2);
  function corners(box) {
    if (Array.isArray(box[0])) return box;
    const [x, y, r, b] = box;
    return [
      [x, y],
      [r, y],
      [r, b],
      [x, b],
    ];
  }
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
  const cross = (u, v) => u[0] * v[1] - u[1] * v[0];
  const side = (a, b, p) => cross(sub(b, a), sub(p, a));
  const next = (i) => (i + 1) % 4;
  function valid(points) {
    return (
      [0, 1].every((axis) => {
        const values = points.map((p) => p[axis]);
        return Math.max(...values) - Math.min(...values) >= 0.02;
      }) &&
      points.every(
        (p, i) => side(p, points[next(i)], points[next(next(i))]) > 1e-5,
      )
    );
  }
  function contains(box, p) {
    const points = corners(box);
    return points.every((a, i) => side(a, points[next(i)], p) >= -1e-8);
  }
  // Keep the threshold anchored at the same fraction of each jamb when it tilts.
  function moveEndpoint(p, before, after) {
    let distance = Infinity,
      result;
    before.forEach((a, i) => {
      const j = next(i),
        [dx, dy] = sub(before[j], a);
      const t = clamp(
        ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy),
      );
      const error = Math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1]);
      if (error < distance) {
        distance = error;
        result = after[i].map((v, k) => clamp((1 - t) * v + t * after[j][k]));
      }
    });
    return result;
  }
  function direction(g, w, h) {
    const dx = (g.line_end[0] - g.line_start[0]) * w,
      dy = (g.line_end[1] - g.line_start[1]) * h;
    const k = (g.reverse ? -1 : 1) / (Math.hypot(dx, dy) || 1);
    return [k * dy, -k * dx];
  }
  function handles(g, w, h) {
    const [x, y] = mid(g),
      [nx, ny] = direction(g, w, h);
    const tip = [x + (nx * 34) / w, y + (ny * 34) / h];
    return {
      arrow: tip,
      center: [x, y],
      ...(g.door_box ? corners(g.door_box) : [g.line_start, g.line_end]),
    };
  }
  function segment(g, center, n, w, h) {
    const b = corners(g.door_box || [0, 0, 1, 1]),
      sign = g.reverse ? -1 : 1;
    const d = [(-n[1] * sign) / w, (n[0] * sign) / h];
    const reach = g.door_box
      ? Infinity
      : Math.hypot(
          (g.line_start[0] - g.line_end[0]) * w,
          (g.line_start[1] - g.line_end[1]) * h,
        ) / 2;
    let lo = -reach,
      hi = reach;
    // Clip the oriented line against all four interior half-planes.
    for (let i = 0; i < 4; i++) {
      const edge = sub(b[next(i)], b[i]),
        offset = cross(edge, sub(center, b[i]));
      const slope = cross(edge, d);
      if (Math.abs(slope) < 1e-14) {
        if (offset < -1e-10) return null;
      } else if (slope > 0) lo = Math.max(lo, -offset / slope);
      else hi = Math.min(hi, -offset / slope);
    }
    if (hi <= lo) return null;
    const point = (t) => center.map((x, i) => clamp(x + d[i] * t));
    const a = point(lo),
      z = point(hi);
    if (
      !Number.isFinite(lo + hi) ||
      Math.hypot(a[0] - z[0], a[1] - z[1]) < 0.02
    )
      return null;
    return { ...g, line_start: a, line_end: z };
  }
  function toggle(g, w, h) {
    if (g.door_box) return { ...g, door_box: null };
    const [x, y] = mid(g);
    const rx = Math.max(0.08, Math.abs(g.line_start[0] - g.line_end[0]) / 2);
    const ry = Math.max(0.12, Math.abs(g.line_start[1] - g.line_end[1]) / 2);
    return (
      segment(
        {
          ...g,
          door_box: [
            clamp(x - rx),
            clamp(y - ry),
            clamp(x + rx),
            clamp(y + ry),
          ],
        },
        [x, y],
        direction(g, w, h),
        w,
        h,
      ) || g
    );
  }
  function pick(g, p, w, h) {
    const hits = Object.entries(handles(g, w, h)).map(([name, q]) => [
      name,
      Math.hypot((q[0] - p[0]) * w, (q[1] - p[1]) * h),
    ]);
    hits.sort((a, b) => a[1] - b[1]);
    let key = hits[0][0];
    if (hits[0][1] > 15) {
      const box = g.door_box;
      key = box
        ? contains(box, p)
          ? "move"
          : "draw"
        : hits.find(([k]) => k === "0" || k === "1")[0];
    }
    return { g: structuredClone(g), p, key };
  }
  function move({ g, p, key }, q, w, h) {
    const box = g.door_box,
      center = mid(g),
      n = direction(g, w, h);
    if (key === "arrow") {
      const dx = (q[0] - center[0]) * w,
        dy = (q[1] - center[1]) * h,
        l = Math.hypot(dx, dy);
      return l < 4 ? null : segment(g, center, [dx / l, dy / l], w, h);
    }
    if (key === "center" && box) return segment(g, q, n, w, h);
    if (key === "move" || key === "center") {
      const bounds = box ? corners(box) : [g.line_start, g.line_end];
      const shift = q.map((v, i) =>
        clamp(
          v - p[i],
          -Math.min(...bounds.map((b) => b[i])),
          1 - Math.max(...bounds.map((b) => b[i])),
        ),
      );
      const translate = (arr) => arr.map((v, i) => clamp(v + shift[i % 2]));
      return {
        ...g,
        line_start: translate(g.line_start),
        line_end: translate(g.line_end),
        door_box: box ? bounds.map(translate) : null,
      };
    }
    if (!box) {
      const a = key === "0" ? q : g.line_start,
        b = key === "1" ? q : g.line_end;
      return Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.02
        ? null
        : { ...g, line_start: a, line_end: b };
    }
    if (key !== "draw") {
      const before = corners(box),
        after = before.slice();
      after[Number(key)] = q.map((v) => clamp(v));
      if (!valid(after)) return null;
      // Adjusting the lintel must not lift or tilt a calibrated floor threshold.
      // Preserve its line for the farther corner of each opposite pair.
      const distance = (i) =>
        Math.abs(side(g.line_start, g.line_end, before[i]));
      if (distance(Number(key)) > distance((Number(key) + 2) % 4) + 1e-8)
        return segment({ ...g, door_box: after }, center, n, w, h);
      const line_start = moveEndpoint(g.line_start, before, after),
        line_end = moveEndpoint(g.line_end, before, after);
      if (Math.hypot(...sub(line_end, line_start)) < 0.02) return null;
      return { ...g, door_box: after, line_start, line_end };
    }
    const b = [
      Math.min(q[0], p[0]),
      Math.min(q[1], p[1]),
      Math.max(q[0], p[0]),
      Math.max(q[1], p[1]),
    ];
    if (Math.min(b[2] - b[0], b[3] - b[1]) < 0.022) return null;
    const c = [
      (b[0] + b[2]) / 2,
      b[1] + (b[3] - b[1]) * (Math.abs(n[1]) > 0.86 ? 0.9 : 0.5),
    ];
    return segment({ ...g, door_box: b }, c, n, w, h);
  }
  function draw(ctx, g, w, h, editing = false, color = "#dceab8") {
    const px = ([x, y]) => [w * x, h * y],
      points = handles(g, w, h);
    const m = px(points.center),
      tip = px(points.arrow),
      n = direction(g, w, h);
    const outline = g.outline || (g.door_box && corners(g.door_box));
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 2;
    ctx.shadowColor = "#001c10";
    ctx.shadowBlur = 4;
    if (outline) {
      ctx.beginPath();
      ctx.moveTo(...px(outline[0]));
      for (const p of outline.slice(1)) ctx.lineTo(...px(p));
      ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([5, 4]);
    }
    ctx.beginPath();
    ctx.moveTo(...px(g.line_start));
    ctx.lineTo(...px(g.line_end));
    ctx.stroke();
    ctx.setLineDash([]);
    if (editing) {
      for (const [key, p] of Object.entries(points)) {
        ctx.beginPath();
        ctx.arc(...px(p), key === "arrow" ? 10 : 6, 0, Math.PI * 2);
        ctx.fillStyle = "#174936";
        ctx.fill();
        ctx.stroke();
      }
    }
    ctx.beginPath();
    ctx.moveTo(...m);
    ctx.lineTo(...tip);
    for (const s of [-1, 1]) {
      ctx.moveTo(...tip);
      ctx.lineTo(
        tip[0] - n[0] * 7 + s * n[1] * 5,
        tip[1] - n[1] * 7 - s * n[0] * 5,
      );
    }
    ctx.stroke();
    ctx.shadowBlur = 0;
    TrackSmoother.sides(ctx, m, [n[0] * 1.5, n[1] * 1.5]);
    ctx.restore();
  }
  const hint = (g) =>
    g.door_box
      ? "Drag corners to fit. Set the center where feet cross. Point the arrow inside."
      : "Drag the ends or point the arrow inside.";
  return { draw, pick, move, toggle, mid, hint, direction, corners, contains };
})();
