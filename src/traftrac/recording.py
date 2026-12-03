"""Sample the original recording independently of browser repaint/JPEG timing."""

import math

import cv2

from traftrac.video import frame_seconds


class Recording:
    def __init__(self, source, target):
        if not 1 <= target <= 60:
            raise ValueError("Invalid tracking rate.")
        self.info = source["info"]
        self.fps = self.info["fps"]
        self.stride = max(1, math.ceil(self.fps / target))
        self.rate = max(1, self.fps / self.stride)
        self.capture = cv2.VideoCapture(source["path"])
        if not self.capture.isOpened():
            raise ValueError("Could not read this recording.")
        self.index = -1
        self.time = -1
        self.pending = False
        self.ended = False

    def close(self):
        self.capture.release()

    def step(self, engine, until):
        if self.ended:
            return None
        while not self.pending:
            if not self.capture.grab():
                self.ended = True
                if self.index < 0:
                    raise ValueError("Empty recording.")
                return None
            self.index += 1
            self.time = (
                self.index / self.fps
                if self.info.get("use_frame_clock")
                else frame_seconds(self.capture, self.index, self.fps, self.time)
            )
            self.pending = self.index % self.stride == 0
        if self.time > until:
            return None
        ok, image = self.capture.retrieve()
        if not ok:
            raise ValueError("Unreadable recording frame.")
        self.pending = False
        if not engine.config.door_box and image.shape[:2] != (engine.height, engine.width):
            image = cv2.resize(image, (engine.width, engine.height))
        return engine.process(self.time, self.index, image)
