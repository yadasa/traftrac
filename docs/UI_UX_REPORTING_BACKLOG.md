# UI, UX, and reporting implementation

Implemented in the 0.4 prototype. Hardware validation and deployment work remain in
PRODUCTION_READINESS.md.

1. **Focus view:** enlarge one camera without losing the building totals.
2. **Saved layouts:** reorder cameras and remember each operator's arrangement.
3. **Camera discovery:** list USB cameras by name and discover compatible network cameras.
4. **Setup walkthrough:** guide operators through camera, door, line, and a test crossing.
5. **Calibration checks:** show projected points from every view and flag poor alignment.
6. **Delay calibration:** help measure stream delay with synchronized side-by-side playback.
7. **Service presets:** save names, baselines, cameras, and start times for recurring gatherings.
8. **Operator mode:** show the count and essential controls, with setup tucked away.
9. **Optional track labels:** let operators hide diagnostic numbers while preserving overlays.
10. **Phone layout:** keep live totals and start/stop controls accessible on small screens.
11. **Accessible controls:** audit contrast, keyboard use, focus order, and screen-reader updates.
12. **Persistent health bar:** summarize camera outages, stale frames, and processing delays.
13. **Auditable corrections:** adjust occupancy with a reason while keeping raw crossings intact.
14. **One history:** combine video and camera sessions with search, date, and door filters.
15. **Interactive timeline:** hover for exact counts and zoom into busy arrival periods.
16. **Door reports:** compare arrivals and departures by entrance and time interval.
17. **Service comparisons:** compare peak occupancy, arrival patterns, and totals across dates.
18. **Crossing review:** inspect optional short clips from all views around a disputed event.
19. **Coverage in reports:** mark outages, slow tracking, corrections, and incomplete sessions.
20. **Report delivery:** provide print/PDF layouts, fuller CSV exports, and scheduled exports.

## Practical limits

USB discovery lists Windows device names. ONVIF discovery has parser coverage but awaits
physical network cameras; stream URLs and credentials are entered separately. Delay
calibration uses buffered stills, not automatic clock synchronization. Presets do not
automatically start counting. Layouts are local to the browser. Calibration spread is a
diagnostic, not an accuracy score. Optional crossing clips start disabled. Older sessions
without recorded coverage are marked unknown. Scheduled exports run locally while the
server is open and currently include finished camera sessions. PDF uses browser printing.
