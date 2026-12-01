"""Short-lived torso colour descriptors for same-camera track association.

No face crop, identity database, trained recognition model, or disk storage.
Colour only assists motion-gated association; similar clothes remain ambiguous.
"""

import cv2
import numpy as np


class TorsoColorEncoder:
    def extract_embeddings(self, detections, frame):
        height, width = frame.shape[:2]
        result = []
        for x1, y1, x2, y2 in detections.xyxy:
            w, h = x2 - x1, y2 - y1
            left, right = max(0, int(x1 + w * 0.2)), min(width, int(x2 - w * 0.2))
            top, bottom = max(0, int(y1 + h * 0.28)), min(height, int(y1 + h * 0.72))
            feature = np.zeros(64, dtype=np.float32)
            if right > left and bottom > top:
                crop = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2HSV)
                hs = cv2.calcHist([crop], [0, 1], None, [8, 6], [0, 180, 0, 256]).ravel()
                value = cv2.calcHist([crop], [2], None, [16], [0, 256]).ravel()
                # Hellinger transform keeps broad colours from dominating.
                feature = np.sqrt(
                    np.concatenate((hs / max(1, hs.sum()), value / max(1, value.sum())))
                )
                feature /= max(float(np.linalg.norm(feature)), 1e-8)
            result.append(feature)
        return np.asarray(result, dtype=np.float32).reshape(-1, 64)
