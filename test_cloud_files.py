"""The desk says so at the start when parts of it are only in OneDrive."""

import types

import run_desk


def entry(name, attributes, folder=False):
    return types.SimpleNamespace(
        name=name, path=name, is_dir=lambda follow_symlinks=True: folder,
        stat=lambda follow_symlinks=True: types.SimpleNamespace(st_file_attributes=attributes))


def test_files_that_only_exist_in_the_cloud_are_counted(monkeypatch):
    tree = {"lib": [entry("a.py", 0x20), entry("b.py", 0x400020), entry("sub", 0x10, True)],
            "sub": [entry("c.dll", 0x1020)]}
    monkeypatch.setattr(run_desk.os, "scandir", lambda path: iter(tree[str(path)]))
    assert run_desk.cloud_only(["lib"]) == 2


def test_the_warning_names_the_number_and_what_to_do():
    text = run_desk.cloud_warning(16851)
    assert "16,851" in text and "Always keep on this device" in text
    assert run_desk.cloud_warning(0) is None
