"""The public desk tuning schema and its server-side validation."""

from math import isfinite

# default, min, max, step, display name
NUMBERS = {
    "confidence": (0.45, 0.1, 0.95, 0.05, "Ball confidence"),
    "move_speed": (0.08, 0.01, 0.5, 0.005, "Cue start speed (widths/s)"),
    "still_speed": (0.015, 0.001, 0.07, 0.001, "Rest speed (widths/s)"),
    "window_s": (0.3, 0.05, 1, 0.05, "Motion window (s)"),
    "start_frames": (2, 1, 10, 1, "Start samples"),
    "settle_s": (1.0, 0.2, 4, 0.1, "Settle time (s)"),
    "gone_s": (0.7, 0.1, 3, 0.1, "Ball absent (s)"),
    "gone_frames": (5, 1, 30, 1, "Missing samples"),
    "pocket_radius": (0.035, 0.01, 0.08, 0.001, "Pocket radius (frame widths)"),
    "jersey": (0.65, 0.4, 0.95, 0.05, "Jersey confidence"),
    "stance": (0.5, 0.1, 0.95, 0.05, "Aiming confidence"),
    "rotation": (9, 3, 60, 1, "Commercial rotation (s)"),
}
CHOICES = {
    "fps": (10, [5, 10, 15, 20, 30, 60], "Target detection FPS"),
    "device": ("auto", ["auto", "cpu", "cuda"], "Compute device"),
    "size": ("dual", ["dual", "640", "960", "1280"], "Inference size"),
    "angles": ("auto", ["auto", "switched", "fixed"], "Camera angle handling"),
    "model": (
        "9ball-full60.pt",
        ["9ball-full60.pt", "9ball-reviewed.pt", "9ball-racks.pt"],
        "Ball detector",
    ),
    "replay": ("off", ["off", "on"], "Local shot clips"),
    "accent": ("teal", ["teal", "blue", "gold"], "Broadcast accent"),
}
DEFAULTS = {k: spec[0] for k, spec in {**NUMBERS, **CHOICES}.items()}


def settings(raw):
    if not isinstance(raw, dict) or set(raw) - set(DEFAULTS):
        raise ValueError("Unrecognized detection settings")
    result = DEFAULTS | raw
    for k, (default, lo, hi, _, label) in NUMBERS.items():
        v = result[k]
        if (
            type(v) not in (float, int)
            or not lo <= v <= hi
            or not isfinite(v)
            or (isinstance(default, int) and type(v) != int)
        ):
            raise ValueError(f"{label} must be between {lo} and {hi}")
    if result["still_speed"] >= result["move_speed"]:
        raise ValueError("Rest speed must be below cue start speed")
    for k, (_, choices, label) in CHOICES.items():
        if result[k] not in choices:
            raise ValueError(f"Invalid {label}")
    return result
