# Third-party components

| Component | Role | Upstream license/source |
| --- | --- | --- |
| Supervision | Detection data structures, line-crossing state | [MIT](https://github.com/roboflow/supervision/blob/develop/LICENSE.md) |
| Trackers | ByteTrack and BoT-SORT multi-object tracking | [Apache-2.0](https://github.com/roboflow/trackers/blob/develop/LICENSE) |
| YOLOX, Megvii Inc. and affiliates | COCO person detector and documented ONNX model format | [Apache-2.0](https://github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE), [official ONNX releases](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime) |
| ONNX Runtime / DirectML | Local CPU/GPU model execution | [MIT](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) |
| CAVIAR | Optional doorway test videos | [Dataset attribution and CC BY-SA usage statement](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/) |
| cv2-enumerate-cameras | Windows USB device names and paths | [MIT](https://github.com/lukehugh/cv2_enumerate_cameras) |
| Loveleen Cherub / Pexels | Optional groups-at-station test video | [Source](https://www.pexels.com/video/a-group-of-people-walking-into-a-building-27831075/), [Pexels License](https://www.pexels.com/license/) |

YOLOX preprocessing and output decoding in `detector.py` implement the model interface
described in the upstream ONNX demo. Downloaded weights stay in the local data directory;
they are not included in this repository. Dependency distributions carry their own notices.

Other runtime dependencies include NumPy, pandas, OpenCV, PyAV, FastAPI, Uvicorn,
and Plotly. The optional legacy interface uses Streamlit and streamlit-image-coordinates.
Their licenses remain with their distributions. The interface uses system fonts and
Garden color values; no proprietary font files or church imagery are bundled.
This application's MIT license does not relicense dependencies or sample recordings.

The adaptive display filter is an original implementation informed by the
[One Euro filter](https://gery.casiez.net/1euro/) (Casiez, Roussel, and Vogel, CHI 2012).
Torso-color descriptors and geometric multi-view association are implemented in this
repository; no external person re-identification checkpoint is bundled. See
[tracking research](docs/TRACKING_RESEARCH.md) for algorithm references.
