"""The image starts with any data folder; see container_user.py."""

import pathlib
import re

import pytest

import container_user

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("names", [
    [], ["lost+found"], ["@eaDir", ".DS_Store"], ["uploads"],
    ["app.db", "secret_key", "uploads", "documents", "backups", "demo", "ai_key.json"],
    ["app.db", "something-added-later"],
])
def test_takes_over_an_empty_folder_or_its_own(names):
    assert container_user.may_take_over(names)


@pytest.mark.parametrize("names", [["photos"], ["uploads", "nginx.conf"], ["Documents", "Downloads"]])
def test_leaves_other_peoples_folders_alone(names):
    assert not container_user.may_take_over(names)


def test_the_image_starts_through_it():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert 'ENTRYPOINT ["python", "/app/api/container_user.py"]' in dockerfile
    # A USER line would leave a root-owned data folder unwritable again.
    assert not re.search(r"^USER ", dockerfile, re.M)


def test_outside_the_image_nothing_changes(monkeypatch):
    def no_such_user(name):
        raise KeyError(name)

    monkeypatch.setattr(container_user.pwd, "getpwnam", no_such_user)
    container_user.become_app_user()
