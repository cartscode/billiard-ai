"""Simulate other lamps and cameras on a training picture: tint, level, contrast, shade and noise."""

import cv2
import numpy as np

KEEP = 0.15  # share of pictures left as they are


def relight(image, rng):
    """Return a copy in other light. Nothing moves, so the labels stay valid."""
    if rng.random() < KEEP:
        return image.copy()
    warm, green, level = rng.uniform(-0.32, 0.32), rng.uniform(-0.08, 0.08), rng.uniform(np.log(0.38), np.log(1.45))
    gain = np.exp([level - warm, level + green, level + warm])  # blue, green, red
    ramp = np.linspace(0, 1, 256) ** rng.uniform(0.8, 1.3) * 255
    table = np.clip(ramp[:, None] * gain, 0, 255).astype(np.uint8).reshape(1, 256, 3)
    out = cv2.LUT(image, table)
    h, w = image.shape[:2]
    if rng.random() < 0.35:  # a lamp to one side
        corners = rng.uniform(0.65, 1.1, (2, 2)).astype(np.float32)
        shade = cv2.resize(corners, (w, h), interpolation=cv2.INTER_LINEAR)
        out = cv2.multiply(out, cv2.merge([shade] * 3), dtype=cv2.CV_8U)
    if rng.random() < 0.25:
        out = cv2.GaussianBlur(out, (0, 0), rng.uniform(0.4, 1.6))
    if rng.random() < 0.35:
        grain = rng.normal(0, rng.uniform(3, 16), (h, w, 1)).astype(np.float32)
        out = cv2.add(out, cv2.merge([grain] * 3), dtype=cv2.CV_8U)
    return out
