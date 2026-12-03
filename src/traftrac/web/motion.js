/* Adaptive filtering changes presentation only. Counting uses observed boxes. */
class TrackSmoother {
  constructor() {
    this.tracks = new Map();
    this.lastRender = null;
  }
  static dot(ctx, person, r, bottom = 1) {
    const [x, y] = person.anchor ?? [
      (person.box[0] + person.box[2]) / 2,
      person.box[3],
    ];
    const clipped = y >= bottom - 0.003 - 1e-10;
    ctx.save();
    ctx.globalAlpha *= clipped ? 0.55 : 1;
    ctx.beginPath();
    ctx.arc(r.x + x * r.w, r.y + Math.min(y * r.h, r.h - 5), 4, 0, 2 * Math.PI);
    ctx.fillStyle = clipped ? "#b46041" : "#16683e";
    ctx.fill();
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();
  }
  static crossings(ctx, [x, y], recent) {
    if (!recent.length) return;
    const arrivals = recent.filter((e) => e.direction === "in").length,
      exits = recent.length - arrivals;
    const label = [
      arrivals ? "+" + arrivals + " in" : "",
      exits ? "−" + exits + " out" : "",
    ]
      .filter(Boolean)
      .join("   ");
    ctx.save();
    ctx.font = "bold 14px Arial";
    ctx.textAlign = "center";
    ctx.globalAlpha = 1;
    const width = ctx.measureText(label).width + 16;
    ctx.fillStyle = "#154938";
    ctx.fillRect(x - width / 2, y - 12, width, 24);
    ctx.fillStyle = "white";
    ctx.fillText(label, x, y + 5);
    ctx.restore();
  }
  static sides(ctx, m, n) {
    ctx.save();
    ctx.font = "600 11px Arial";
    ctx.textAlign = "center";
    ctx.fillStyle = "#fff";
    ctx.strokeStyle = "#0b3324";
    ctx.lineWidth = 3;
    for (const [s, label] of [
      [1, "Inside"],
      [-1, "Outside"],
    ]) {
      const p = [m[0] + s * n[0] * 49, m[1] + s * n[1] * 39 + 3];
      ctx.strokeText(label, ...p);
      ctx.fillText(label, ...p);
    }
    ctx.restore();
  }
  clear() {
    this.tracks.clear();
    this.lastRender = null;
  }
  update(boxes, seconds) {
    for (const person of boxes) {
      const b = person.box;
      const raw = [
        (b[0] + b[2]) / 2,
        (b[1] + b[3]) / 2,
        b[2] - b[0],
        b[3] - b[1],
      ];
      let track = this.tracks.get(person.id);
      if (
        !track ||
        seconds - track.time > 0.8 ||
        seconds < track.time ||
        Math.hypot(raw[0] - track.raw[0], raw[1] - track.raw[1]) > 0.4
      ) {
        this.tracks.set(person.id, {
          id: person.id,
          global_id: person.global_id,
          raw,
          filtered: [...raw],
          derivative: [0, 0, 0, 0],
          velocity: [0, 0, 0, 0],
          shown: [...raw],
          spring: [0, 0, 0, 0],
          time: seconds,
        });
        continue;
      }
      const dt = seconds - track.time;
      track.global_id = person.global_id;
      if (dt <= 0) continue;
      const alpha = (cutoff) => 1 / (1 + 1 / (2 * Math.PI * cutoff * dt));
      for (let i = 0; i < 4; i++) {
        const slope = (raw[i] - track.raw[i]) / dt;
        track.derivative[i] += alpha(1) * (slope - track.derivative[i]);
        const cutoff =
          (i < 2 ? 1.8 : 1.2) + (i < 2 ? 7 : 2) * Math.abs(track.derivative[i]);
        const before = track.filtered[i];
        track.filtered[i] += alpha(cutoff) * (raw[i] - track.filtered[i]);
        const speed = Math.max(
          -1.2,
          Math.min(1.2, (track.filtered[i] - before) / dt),
        );
        track.velocity[i] += 0.35 * (speed - track.velocity[i]);
      }
      track.raw = raw;
      track.time = seconds;
    }
  }
  at(seconds) {
    if (this.lastRender !== null && seconds < this.lastRender - 0.05)
      this.clear();
    const dt = Math.max(
      0,
      Math.min(0.05, seconds - (this.lastRender ?? seconds)),
    );
    this.lastRender = seconds;
    const result = [];
    for (const [id, t] of this.tracks) {
      const age = seconds - t.time;
      if (age > 0.55 || age < -0.1) {
        this.tracks.delete(id);
        continue;
      }
      const omega = 36,
        decay = Math.exp(-omega * dt);
      for (let i = 0; i < 4; i++) {
        const target =
          t.filtered[i] +
          (i < 2 ? t.velocity[i] * Math.min(0.09, Math.max(0, age)) : 0);
        const error = t.shown[i] - target,
          c = t.spring[i] + omega * error;
        t.shown[i] = target + (error + c * dt) * decay;
        t.spring[i] = (t.spring[i] - omega * c * dt) * decay;
      }
      const [x, y, w, h] = t.shown;
      result.push({
        id,
        global_id: t.global_id,
        anchor: [t.raw[0], t.raw[1] + t.raw[3] / 2],
        box: [x - w / 2, y - h / 2, x + w / 2, y + h / 2].map((v) =>
          Math.max(0, Math.min(1, v)),
        ),
        alpha: Math.min(1, Math.max(0, (0.55 - age) / 0.25)),
      });
    }
    return result;
  }
}
if (typeof module !== "undefined") module.exports = { TrackSmoother };
else globalThis.TrackSmoother = TrackSmoother;
