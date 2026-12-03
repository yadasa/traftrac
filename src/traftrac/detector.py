"""YOLOX ONNX adapter. Supervision and Trackers receive only person detections.

Pre/postprocessing follows the YOLOX ONNX model format documented by Megvii:
https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime
No PyTorch runtime or cloud inference service is required.
"""

from __future__ import annotations

import hashlib
import os
import threading
import urllib.request
import uuid
from contextlib import nullcontext
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
import supervision as sv

# DirectML sessions on the same device can fail when their runs overlap.
_DML = threading.Lock()
MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/{name}.onnx"
MODEL_SHA256 = {
    "yolox_s": "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
    "yolox_tiny": "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7",
}


def download_file(url: str, destination: Path, expected_sha256: str | None = None) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if expected_sha256 is None or file_sha256(destination) == expected_sha256:
            return destination
        raise ValueError(f"Checksum mismatch for {destination}; remove it and download again.")
    partial = destination.with_suffix(f".{uuid.uuid4().hex}.part")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "traftrac/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        if expected_sha256 and file_sha256(partial) != expected_sha256:
            raise ValueError("Downloaded file failed its SHA-256 check.")
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class PersonDetector:
    def __init__(self, model_path: Path, threshold: float = 0.1, device: str = "auto"):
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(2, os.cpu_count() or 1)
        available = ort.get_available_providers()
        providers = ["CPUExecutionProvider"]
        if device != "cpu" and "DmlExecutionProvider" in available:
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            providers.insert(0, "DmlExecutionProvider")
        elif device != "cpu" and "CUDAExecutionProvider" in available:
            providers.insert(0, "CUDAExecutionProvider")
        self.guard = _DML if "DmlExecutionProvider" in providers else nullcontext()
        with self.guard:
            self.session = ort.InferenceSession(
                str(model_path), sess_options=options, providers=providers
            )
        self.provider = self.session.get_providers()[0]
        self.input = self.session.get_inputs()[0]
        _, channels, self.height, self.width = self.input.shape
        if channels != 3 or not isinstance(self.height, int) or not isinstance(self.width, int):
            raise ValueError("Expected a YOLOX model with a static NCHW input.")
        self.threshold = threshold
        grid, strides = [], []
        for stride in (8, 16, 32):
            x, y = np.meshgrid(np.arange(self.width // stride), np.arange(self.height // stride))
            grid.append(np.stack((x, y), axis=-1).reshape(-1, 2))
            strides.append(np.full((x.size, 1), stride))
        self.grid = np.concatenate(grid).astype(np.float32)
        self.strides = np.concatenate(strides).astype(np.float32)

    def detect(self, frame: np.ndarray) -> sv.Detections:
        height, width = frame.shape[:2]
        ratio = min(self.height / height, self.width / width)
        resized = cv2.resize(frame, (int(width * ratio), int(height * ratio)))
        padded = np.full((self.height, self.width, 3), 114, dtype=np.uint8)
        padded[: resized.shape[0], : resized.shape[1]] = resized
        # These upstream checkpoints expect BGR values in 0..255, without normalization.
        tensor = np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32)
        with self.guard:
            predictions = self.session.run(None, {self.input.name: tensor})[0][0]
        if predictions.shape != (len(self.grid), 85):
            raise ValueError("Unsupported output: use an official undecoded YOLOX COCO ONNX model.")
        scores = predictions[:, 4] * predictions[:, 5]  # COCO class 0 = person
        selected = scores >= self.threshold
        if not selected.any():
            return sv.Detections.empty()
        raw = predictions[selected]
        centers = (raw[:, :2] + self.grid[selected]) * self.strides[selected]
        sizes = np.exp(np.clip(raw[:, 2:4], -20, 20)) * self.strides[selected]
        boxes = np.concatenate((centers - sizes / 2, centers + sizes / 2), axis=1) / ratio
        boxes[:, (0, 2)] = boxes[:, (0, 2)].clip(0, width)
        boxes[:, (1, 3)] = boxes[:, (1, 3)].clip(0, height)
        valid = (boxes[:, 2] > boxes[:, 0]) & (boxes[:, 3] > boxes[:, 1])
        return sv.Detections(
            xyxy=boxes[valid].astype(np.float32),
            confidence=scores[selected][valid].astype(np.float32),
            class_id=np.zeros(int(valid.sum()), dtype=int),
        ).with_nms(threshold=0.45)

    def warmup(self):
        self.detect(np.zeros((self.height, self.width, 3), dtype=np.uint8))


def prepare_detector(config, directory: Path, device: str = "auto") -> PersonDetector:
    path = download_file(
        MODEL_URL.format(name=config.model),
        directory / f"{config.model}.onnx",
        MODEL_SHA256[config.model],
    )
    return PersonDetector(path, config.detection_threshold, device)
