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
    "people": ("on", ["on", "off"], "Player detection during play"),
    "angles": ("auto", ["auto", "switched", "fixed"], "Camera angle handling"),
    "model": (
        "9ball-hall.pt",
        ["9ball-hall.pt", "9ball-light.pt", "9ball-full60.pt", "9ball-reviewed.pt", "9ball-racks.pt"],
        "Ball detector",
    ),
    "replay": ("off", ["off", "on"], "Local shot clips"),
    "accent": ("teal", ["teal", "blue", "gold"], "Broadcast accent"),
}
DEFAULTS = {k: spec[0] for k, spec in {**NUMBERS, **CHOICES}.items()}

# From heaviest to lightest. The speeds and accuracy behind the notes are in docs/step3/README.md.
PRESETS = [
    dict(name="Best", settings=dict(size="dual", people="on"),
         note="Needs a graphics card. Looks at every picture twice."),
    dict(name="Balanced", settings=dict(size="1280", people="on"),
         note="For a small graphics card."),
    dict(name="Light", settings=dict(size="960", people="off"),
         note="No graphics card needed. Does not look at players, so shooters follow turn order."),
]


def preset(chosen):
    """The name of the preset these settings match, or None."""
    return next((p["name"] for p in PRESETS if p["settings"].items() <= chosen.items()), None)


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
    if result["model"] in ("9ball-hall.pt", "9ball-light.pt") and result["size"] == "640":
        raise ValueError("This ball detector misses many balls at size 640. Choose 960 or larger, or another detector.")
    return result
