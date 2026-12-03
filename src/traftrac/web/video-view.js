/* Display only. The source and saved geometry always use the full frame. */
class VideoView {
  static maxZoom = 12;
  zoom = 1;
  center = [0.5, 0.5];

  constructor(video, canvas) {
    this.video = video;
    this.canvas = canvas;
  }

  rect(bounds = this.canvas.getBoundingClientRect(), zoom = this.zoom) {
    const { width, height } = bounds;
    const vw = this.video.videoWidth || 16,
      vh = this.video.videoHeight || 9;
    const ratio = Math.min(width / vw, height / vh) * zoom;
    const w = vw * ratio,
      h = vh * ratio;
    // Keep letterboxed axes centered. Never pan beyond the edge of the frame.
    const offset = (viewport, size, c) =>
      size <= viewport
        ? (viewport - size) / 2
        : Math.min(0, Math.max(viewport - size, viewport / 2 - c * size));
    return {
      x: offset(width, w, this.center[0]),
      y: offset(height, h, this.center[1]),
      w,
      h,
    };
  }

  sourceAt(x, y, rect = this.rect()) {
    return [(x - rect.x) / rect.w, (y - rect.y) / rect.h];
  }

  // Place a source point at a viewport pixel for cursor zoom and dragging.
  place(point, x, y, zoom = this.zoom) {
    const bounds = this.canvas.getBoundingClientRect();
    this.zoom = Math.min(VideoView.maxZoom, Math.max(1, zoom));
    const { w, h } = this.rect(bounds);
    if (!w || !h) return;
    this.center = [
      point[0] + (bounds.width / 2 - x) / w,
      point[1] + (bounds.height / 2 - y) / h,
    ];
    this.center = this.sourceAt(
      bounds.width / 2,
      bounds.height / 2,
      this.rect(bounds),
    );
  }

  zoomAt(zoom, x, y) {
    const bounds = this.canvas.getBoundingClientRect();
    x ??= bounds.width / 2;
    y ??= bounds.height / 2;
    const rect = this.rect(bounds);
    if (!rect.w || !rect.h) return;
    x = Math.max(rect.x, Math.min(rect.x + rect.w, x));
    y = Math.max(rect.y, Math.min(rect.y + rect.h, y));
    this.place(this.sourceAt(x, y, rect), x, y, zoom);
  }

  focus(points, bottomInset = 0) {
    const bounds = this.canvas.getBoundingClientRect();
    const { w, h } = this.rect(bounds, 1);
    if (!w || !h) return;
    const xs = points.map((p) => p[0]),
      ys = points.map((p) => p[1]);
    const dx = Math.max(...xs) - Math.min(...xs),
      dy = Math.max(...ys) - Math.min(...ys);
    const zoom = Math.min(
      (0.74 * bounds.width) / (w * dx),
      (0.62 * bounds.height) / (h * dy),
    );
    this.place(
      [Math.min(...xs) + dx / 2, Math.min(...ys) + dy / 2],
      bounds.width / 2,
      (bounds.height - Math.min(bottomInset, bounds.height * 0.2)) / 2,
      zoom,
    );
  }

  fit() {
    this.zoom = 1;
    this.center = [0.5, 0.5];
  }

  // CSS scales about the center. Draw on the unscaled canvas so dot, text
  // and handle sizes stay legible and hit targets use real screen pixels.
  render(bounds) {
    const r = this.rect(bounds);
    const tx = r.x + (r.w - bounds.width) / 2,
      ty = r.y + (r.h - bounds.height) / 2;
    const transform =
      this.zoom === 1 ? "" : `translate(${tx}px, ${ty}px) scale(${this.zoom})`;
    if (this.transform !== transform) {
      this.video.style.transform = transform;
      this.transform = transform;
    }
    return r;
  }
}
