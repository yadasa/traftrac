# Third-party components

| Component | Role | Upstream license/source |
| --- | --- | --- |
| Supervision | Detection data structures, line-crossing state | [MIT](https://github.com/roboflow/supervision/blob/develop/LICENSE.md) |
| Trackers | ByteTrack multi-object tracking | [Apache-2.0](https://github.com/roboflow/trackers/blob/develop/LICENSE) |
| YOLOX, Megvii Inc. and affiliates | COCO person detector and documented ONNX model format | [Apache-2.0](https://github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE), [official ONNX releases](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime) |
| ONNX Runtime | CPU model execution | [MIT](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) |
| CAVIAR | Optional doorway test videos | [Dataset attribution and CC BY-SA usage statement](https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/) |

YOLOX preprocessing and output decoding in `detector.py` implement the model interface
described in the upstream ONNX demo. Downloaded weights stay in the local data directory;
they are not included in this repository. Dependency distributions carry their own notices.

Other runtime dependencies include NumPy, pandas, OpenCV, PyAV, Streamlit,
streamlit-image-coordinates, and Plotly. Their licenses remain with their distributions.
This application's MIT license does not relicense dependencies or sample recordings.
