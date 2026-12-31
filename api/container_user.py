"""Start the container with any data folder, then run as the unprivileged user.

Docker creates a host folder mounted at /data as root, which the app's user
cannot write to. So the container starts as root just long enough to hand that
folder over, and nothing else runs with those rights. This is the image's
entrypoint; ``manage`` calls it too, for ``docker compose exec``.
"""

import os
import pwd
import sys
from pathlib import Path

APP_USER = "app"
# What this app keeps in its data folder.
_MARKERS = {"app.db", "secret_key"}
_KNOWN = _MARKERS | {"ai_key.json", "backups", "demo", "documents", "lost+found", "uploads"}


def may_take_over(names: list[str]) -> bool:
    """Only an empty folder or one of ours: a mistyped mount such as a home
    directory must never have its owner changed."""
    names = [name for name in names if not name.startswith((".", "@"))]  # NAS and desktop files
    return bool(_MARKERS.intersection(names)) or set(names) <= _KNOWN


def _hand_over(folder: Path, uid: int, gid: int) -> None:
    paths = [folder]
    for root, folders, files in os.walk(folder):  # does not follow links
        paths += [Path(root, name) for name in folders + files]
    for path in paths:
        try:
            owner = path.lstat()
            if (owner.st_uid, owner.st_gid) != (uid, gid):
                os.lchown(path, uid, gid)
        except OSError:  # a share that forbids it: the write check below reports it
            pass


def _stop(message: str) -> None:
    sys.exit(f"\nHousestaff Hub cannot start.\n{message}\n")


def become_app_user() -> None:
    """Does nothing outside the image (no ``app`` user)."""
    try:
        user = pwd.getpwnam(APP_USER)
    except KeyError:
        return
    data = Path(os.environ.get("DATA_DIR", "/data"))
    if os.geteuid() == 0:
        data.mkdir(parents=True, exist_ok=True)
        if not may_take_over(os.listdir(data)):
            _stop("The data folder holds other files. Use an empty folder for the data, for\n"
                  "example /docker/housestaff-hub, not a folder you use for something else.")
        _hand_over(data, user.pw_uid, user.pw_gid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
        os.environ["HOME"] = user.pw_dir
    if not os.access(data, os.W_OK | os.X_OK):
        _stop("The app is not allowed to write to its data folder. On the server, run this\n"
              "with your folder's path, then start the app again:\n"
              f"  sudo chown -R {user.pw_uid}:{user.pw_gid} /path/to/your/data/folder")


if __name__ == "__main__":
    become_app_user()
    os.execvp(sys.argv[1], sys.argv[1:])
