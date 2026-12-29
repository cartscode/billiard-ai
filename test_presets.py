"""Best, Balanced and Light are names for tested settings. Nothing else changes with them."""

import pytest

from desk_config import DEFAULTS, PRESETS, settings
from test_capture_loop import ball, loop  # noqa: F401  (loop is a fixture)
from test_safe_scoring import client  # noqa: F401  (client is a fixture)


def test_presets_run_from_heaviest_to_lightest_and_are_valid():
    assert [p["name"] for p in PRESETS] == ["Best", "Balanced", "Light"]
    assert [p["settings"] for p in PRESETS] == [
        dict(size="dual", people="on"), dict(size="1280", people="on"), dict(size="960", people="off")]
    for p in PRESETS:
        settings(p["settings"])


def test_the_default_is_best_and_older_saved_settings_still_load():
    assert {k: DEFAULTS[k] for k in ("size", "people")} == PRESETS[0]["settings"]
    old = {k: v for k, v in DEFAULTS.items() if k != "people"}
    assert settings(old)["people"] == "on"


def test_the_page_gets_the_presets_from_the_server(client):  # noqa: F811
    assert client.get("/desk/config").json["presets"] == PRESETS


@pytest.mark.parametrize("people, asked", [("on", True), ("off", False)])
def test_light_leaves_out_player_analysis(loop, people, asked):  # noqa: F811
    loop(lambda i: [ball("cue_ball", 0.3, 0.5)], samples=12, settings=dict(people=people, angles="fixed"))
    assert loop.classified is asked


@pytest.mark.parametrize("people, loaded", [("on", True), ("off", False)])
def test_light_does_not_load_the_player_models(loop, people, loaded):  # noqa: F811
    loop(lambda i: [ball("cue_ball", 0.3, 0.5)], samples=12, settings=dict(people=people))
    assert bool(loop.networks) is loaded
