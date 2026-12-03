# Operating the prototype

Connect cameras on Today, then use Setup to check the door line with an actual
crossing. A primary view counts each door unless calibrated floor fusion is selected.
Overlapping views need matching floor coordinates and measured delay. A second view
alone does not establish accurate fusion.

USB devices are listed by name on Windows. A saved device path prevents silently opening
another camera when the named device disappears. ONVIF discovery listens briefly on the
local IPv4 network; enter the manufacturer's RTSP or HTTP URL separately. Physical network
cameras have not yet been validated.

Choose a service preset or enter a name and starting headcount. Start creates a new count.
Presets do not schedule counting. A setup test is saved separately. Finish it before a
service. Operator mode hides setup. Focus and camera order stay in this browser.

To watch the local server and restart it after a crash, launch `python -m traftrac.supervisor`.
Windows users can run `scripts/start-at-signin.ps1 -DataDirectory "D:\path\to\data"`
to launch it after signing in. Remove Traftrac.lnk from the user Startup folder to disable it.
Startup stays idle unless the latest count was an unfinished live service with a matching
saved layout and less than six hours since saved progress. Older services and unfinished tests
are marked interrupted. Restarts begin new anonymous tracks. They preserve committed events
and record a coverage gap. Use Correct to enter the actual headcount after coverage returns,
even if the estimate already matches. Open gaps keep the warning active.

The health bar shows camera freshness and storage backlog. Counts enter a bounded
background journal so slow disk writes do not stall inference. Wait until Saving ends
before closing the server. Abrupt power loss can lose pending writes. Storage failures
stop the count and remain visible; do not assume a failed save is complete.

Corrections change estimated occupancy, require a reason, and preserve raw crossing
totals. Negative estimates stay visible. Reports distinguish incomplete recordings,
corrections, slow tracking, missing coverage, and older unknown coverage.

Crossing clips are off by default. Enable them before a count. Available JPEG frames
cover roughly two seconds before/after a crossing. A separate bounded memory buffer
(up to eight seconds, 240 frames or 12 MB per camera) supports frozen calibration views even
with clip retention off. Encoding preserves recorded timing. Missing or incomplete
views are marked. The cap stops additional clips without removing older clips.

Reports has filtered history, comparisons, per-door and interval tables, CSV/ZIP downloads,
and printing / Save as PDF. Local export schedules use this computer's time and require
the server to run. They include finished camera counts started within the lookback window.
Video sessions remain manually exportable. Check manifests and reported failures.

Storage also includes service-settings.json (presets and export/clip preferences), clips/
(optional review video), and exports/ (local ZIPs and manifests). Keep camera-config.json
private: stream URLs may contain credentials. Reports omit stream URLs and device paths.
Back up the database, settings, and any retained clips together. Automatic retention,
crash recovery, installation, authentication, and full-service accuracy validation remain
deployment work.
