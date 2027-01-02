"""Simulate other lamps and cameras on a training picture: tint, level, contrast, colour, haze, shade, blur, noise and compression."""

import cv2
import numpy as np

KEEP = 0.15  # share of pictures left as they are


def relight(image, rng):
    """Return a copy in other light. Nothing moves, so the labels stay valid."""
    if rng.random() < KEEP:
        return image.copy()
    warm, green, level = rng.uniform(-0.32, 0.32), rng.uniform(-0.2, 0.2), rng.uniform(np.log(0.38), np.log(1.45))
    gain = np.exp([level - warm, level + green, level + warm])  # blue, green, red
    ramp = np.linspace(0, 1, 256) ** rng.uniform(0.8, 1.3) * 255
    table = np.clip(ramp[:, None] * gain, 0, 255).astype(np.uint8).reshape(1, 256, 3)
    out = cv2.LUT(image, table)
    if rng.random() < 0.35:  # washed-out or strong colour
        grey = cv2.cvtColor(cv2.cvtColor(out, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        much = rng.uniform(0.35, 1.25)
        out = cv2.addWeighted(out, much, grey, 1 - much, 0)
    if rng.random() < 0.25:  # haze or a stray lamp in the lens: black turns grey
        lift = rng.uniform(15, 85)
        out = cv2.convertScaleAbs(out, alpha=1 - lift / 255 * rng.uniform(1, 1.6), beta=lift)
    h, w = image.shape[:2]
    if rng.random() < 0.35:  # a lamp to one side
        corners = rng.uniform(0.65, 1.1, (2, 2)).astype(np.float32)
        shade = cv2.resize(corners, (w, h), interpolation=cv2.INTER_LINEAR)
        out = cv2.multiply(out, cv2.merge([shade] * 3), dtype=cv2.CV_8U)
    if rng.random() < 0.25:
        out = cv2.GaussianBlur(out, (0, 0), rng.uniform(0.4, 2.4))
    if rng.random() < 0.35:
        grain = rng.normal(0, rng.uniform(3, 16), (h, w, 1)).astype(np.float32)
        out = cv2.add(out, cv2.merge([grain] * 3), dtype=cv2.CV_8U)
    if rng.random() < 0.25:
        out = cv2.imdecode(cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(12, 60))])[1], 1)
    return out
