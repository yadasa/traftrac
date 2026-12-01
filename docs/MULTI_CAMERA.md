# Cameras and doors

Open `/cameras` on the local server. This dashboard captures USB and network cameras
in Python, so counting can continue when the browser is hidden or closed. The server
must remain running and the computer must stay awake.

## One physical doorway, one counting rule

Add a door for each physical entrance/exit. Assign its cameras to that door.
The starting headcount applies once to the whole building, not once per camera.
Crossings at separate doors contribute to the same occupancy timeline. Each report
also includes totals by door and the camera sources for each crossing.

Two modes are available:

- **One counting view:** select a primary camera and calibrate its image line. Other
  cameras remain visible but do not add counts. This is the appropriate starting mode
  before overlapping views have been calibrated.
- **Combined views:** map every enabled camera to the same floor rectangle. The
  system associates observations in that shared space and counts on one shared line.
  Two camera detections of a matched person produce one crossing. There is no broad
  time window that suppresses a second person walking directly behind the first.

Combining two views does not recover a person who is completely hidden in both.
Choose fixed, complementary angles that show people's feet near the threshold.

## Sources

1. Add a camera, name it, choose its door, and select a source.
2. For USB, enter the device index on the computer running the server, usually `0`
   for the first camera. Close applications already using it. Friendly device discovery
   is still future work. The separate Video page retains browser-based USB capture.
3. For wireless cameras, use an RTSP/RTSPS or HTTP/HTTPS video stream supplied by the
   camera. A vendor's web sign-in page is not a video stream. Credentials have separate
   fields. The prototype does not yet discover ONVIF cameras automatically.
4. For recordings, choose the local file or the four-person test clip. Connecting shows
   a paced preview; starting a count restarts all recordings together. Recording EOF
   finishes an all-recording count. Mixed recording/live setups require an explicit stop.
5. Connect cameras, calibrate, then start a count. Stop count saves the events; Disconnect
   also releases the devices. Editing configuration requires stopping the count.

Capture requests 1280 × 720 at 30 fps for USB. Each source retains only its latest raw
frame and preview JPEG. A single inference worker visits cameras fairly; adding views
reduces the processing rate available per view. Preview and inference run independently.
The settings rate is a target, not a throughput guarantee. The current configuration
limit of 16 cameras is not a demonstrated capacity rating.

On Windows the MJPEG format is selected after size/rate changes: the NexiGo driver
otherwise reverted to YUY2 and delivered about 10 fps. With the corrected order, the
app measured approximately 30 fps capture. Other camera models still need verification.

Network readers reconnect with bounded backoff. An offline view is excluded from fresh
fusion observations; another calibrated view can continue contributing. The dashboard
shows camera status. Camera downtime is not yet recorded as a reportable coverage interval.

## Calibrate overlapping views

1. Stop the count and edit the door. Choose Combined views.
2. Measure a rectangular, flat floor area around the entrance. Enter its width and
   depth in metres. All views must use this same rectangle and orientation.
3. Open Calibrate for each camera. Select the same four physical floor corners in the
   numbered order shown in the reference diagram. The image points form a convex
   quadrilateral; their visual left/right order can differ between camera angles.
4. Place the door's shared line in the floor diagram. Reverse the IN direction if needed.
   The individual camera's image line is used only in One counting view mode.
5. Walk through individually, side by side, and in close succession. Check that floor
   points from different cameras align. Adjust physical measurements and calibration
   before increasing the matching distance, which can associate neighboring people.
6. If a network stream arrives later than another, measure the difference using a
   visible shared movement and enter each camera's Stream delay in milliseconds.
   Geometry history is held back to align corrected capture times; raw video is not queued.
   The synchronization window rejects observations too old to match.

The current synchronization uses host receipt times plus configured delays, not hardware
triggers or NTP timestamps from the cameras. Variable network delay can still create
association errors. Sloped floors, stairs, camera movement, severe lens distortion,
incorrect corners, and hidden feet violate the current mapping assumptions. A detection
area crop can remove irrelevant image regions; it is not a substitute for calibration.

## Storage and recovery

`camera-config.json` lives in the local data directory. Camera passwords are stored there
in plaintext; configuration API responses and saved session reports omit those fields.
Reports also omit stream URLs. Keep this file out of Git and restrict access to the local
data directory. Blank credential fields preserve the current credentials when the stream
URL is unchanged. An OS credential store is future work.

Multi-camera sessions use additional SQLite tables and preserve existing Video-page
sessions. The two histories are currently separate. Multi-camera reports contain crossings
and occupancy, but do not record raw video or a full tracking replay. A graceful stop saves
processed events. Abrupt power loss does not automatically resume a count. Stopping does
not drain an entire configured network-delay window; review delayed crossings near the end.

Validation so far includes real USB capture, HTTP/MJPEG reconnect tests, separate-door and
occlusion simulations, and two simultaneous copies of the same real recording. Two copies
test deduplication and throughput, not calibration between physical camera angles. Actual
RTSP hardware, wireless delay variation, and multi-angle footage still need field testing.
