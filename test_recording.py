"""Adding a recording from the page. It is written to the videos folder only when it is a real video."""

import cv2
import numpy as np
import pytest

import access
import matchdesk as desk
from test_safe_scoring import client  # noqa: F401  (client is a fixture)


@pytest.fixture
def film(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "ROOT", tmp_path)
    path = tmp_path / "made.mp4"
    video = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 90))
    video.write(np.zeros((90, 160, 3), np.uint8))
    video.release()
    return path.read_bytes()


def send(client, data, name="table.mp4", **headers):  # noqa: F811
    return client.post("/desk/recording?name=" + name, data=data, headers={"X-Desk": "recording", **headers})


def test_a_recording_is_added_under_a_name_of_its_own(client, film, tmp_path):  # noqa: F811
    names = [send(client, film).json["name"] for _ in range(2)]
    assert len(set(names)) == 2 and desk.recorded() == sorted(names)
    assert (tmp_path / "videos" / names[0]).read_bytes() == film


@pytest.mark.parametrize("data,name", [(b"bad", "table.mp4"), (b"#EXTM3U\nhttp://x/y", "table.mp4"),
                                       (b"<x>", "table.mp4"), (b"", "table.mp4"), (b"x", "table.exe")])
def test_anything_else_leaves_nothing_behind(client, film, tmp_path, data, name):  # noqa: F811
    assert send(client, data, name).status_code in (400, 413)
    assert not list((tmp_path / "videos").glob("*"))


def test_a_name_cannot_leave_the_folder(client, film, tmp_path):  # noqa: F811
    name = send(client, film, "..%2F..%2Fup.mp4").json["name"]
    assert (tmp_path / "videos" / name).is_file() and "/" not in name


def test_it_needs_the_page_header(client, film):  # noqa: F811
    assert client.post("/desk/recording?name=a.mp4", data=film).status_code == 400


def test_the_practice_desk_takes_no_recordings(client, film, monkeypatch):  # noqa: F811
    monkeypatch.setattr(desk, "SIMULATION", True)
    assert send(client, film).status_code == 400


def test_recordings_and_training_pictures_stay_on_the_desk_computer():
    import App

    ours = {r.endpoint for r in App.app.url_map.iter_rules() if r.endpoint.startswith("sba.")}
    assert ours and ours | {"desk.recording"} <= access.HERE
