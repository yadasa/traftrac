# Production-readiness work

The current app handles one entrance, a visible browser tab, local inference, and explicit
count start/finish. These are the next improvements, in suggested order.

1. **Validate at the actual entrance.** Label service-length recordings by hand. Include
   groups walking together, children, wheelchairs, bags, greetings at the door, re-entry,
   changing light, and simultaneous movement in both directions. Measure entry errors,
   exit errors, and occupancy drift over time on footage held out from calibration.
2. **Set up the camera and calibration.** Choose a stable mount and view of the whole
   threshold. Save a camera profile and line per entrance. Detect camera movement and
   blockage; make it clear when the estimate needs review.
3. **Run unattended capture.** Move webcam capture into a supervised local worker so
   counting continues when the browser is hidden or closed. Add reconnect backoff,
   device identity, health signals, and explicit gaps in the timeline after outages.
4. **Measure the target computer.** Benchmark sustained capture FPS, inference FPS,
   event delay, memory, and CPU/GPU load over a whole service. Test CPU fallback and
   thermal throttling. Choose model and resolution against measured counting error.
5. **Support operator corrections.** Add auditable count adjustments, service start/end,
   a confirmed baseline, and reviewable event timestamps. Keep raw crossing totals
   separate from manual adjustments. Provide wall-clock timestamps for live counts.
6. **Package and recover.** Build a Windows installer, a launcher, health checks, log
   rotation, versioned database migrations, safe updates, crash recovery, and autostart.
   Restore an interrupted count with a clear uncertainty gap instead of silently resetting.
7. **Set retention and access.** Add configurable retention, disk limits, backup/restore,
   and a choice about retaining review footage. If remote access is needed, design
   authentication, roles, and HTTPS before exposing the currently local-only server.
8. **Expand reporting and coverage.** Add service comparisons and scheduled exports.
   Multiple doors need synchronized event clocks, shared service baselines, and explicit
   per-door outage handling before their counts can be combined reliably.

The first release decision should depend on a full-service manual comparison and a
physical camera soak test. Smooth playback and passing unit tests do not establish
attendance accuracy.
