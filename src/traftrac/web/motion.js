/* Adaptive filtering changes presentation only. Counting uses observed boxes. */
class TrackSmoother {
  constructor() {
    this.tracks = new Map();
    this.lastRender = null;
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
