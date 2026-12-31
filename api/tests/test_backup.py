"""``manage backup`` and ``manage restore`` (spec: phase 7)."""

import io
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
from contextlib import closing
from pathlib import Path

import pytest

from services.backup import BackupError, create_backup, restore_backup

API_DIR = Path(__file__).resolve().parents[1]
PDF_NAME = "0123456789abcdef0123456789abcdef.pdf"


def _titles(data: Path) -> list[str]:
    with closing(sqlite3.connect(data / "app.db")) as db:
        return [row[0] for row in db.execute("select title from articles order by title")]


def _make_data(data: Path, title: str = "kept") -> Path:
    (data / "uploads").mkdir(parents=True)
    with closing(sqlite3.connect(data / "app.db")) as db:
        db.execute("create table auth_credentials (role text, token_version integer)")
        db.execute("insert into auth_credentials values ('chief', 3)")
        db.execute("create table articles (title text)")
        db.execute("insert into articles values (?)", (title,))
        db.commit()
    (data / "uploads" / PDF_NAME).write_bytes(b"%PDF-" + title.encode())
    (data / "secret_key").write_text(title * 12)
    return data


@pytest.fixture
def data(tmp_path):
    return _make_data(tmp_path / "data")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class TestBackup:
    def test_private_timestamped_archive_with_every_part(self, data):
        archive = create_backup(data)
        assert archive.parent == data / "backups"
        assert archive.name.startswith("housestaff-hub-backup-20")
        assert _mode(archive) == 0o600
        with tarfile.open(archive) as tar:
            assert sorted(tar.getnames()) == ["app.db", f"uploads/{PDF_NAME}"]
        assert list(archive.parent.iterdir()) == [archive]  # no scratch files left

    def test_archive_is_private_even_with_a_loose_umask(self, data):
        previous = os.umask(0)
        try:
            archive = create_backup(data)
        finally:
            os.umask(previous)
        assert _mode(archive) == 0o600
        assert _mode(archive.parent) == 0o700

    def test_backups_in_the_same_second_do_not_overwrite(self, data, monkeypatch):
        monkeypatch.setattr("services.backup._stamp", lambda: "20260101T000000Z")
        assert len({create_backup(data) for _ in range(3)}) == 3

    def test_uncommitted_writes_are_left_out(self, data, tmp_path):
        with closing(sqlite3.connect(data / "app.db")) as writer:
            writer.execute("insert into articles values ('uncommitted')")
            archive = create_backup(data)
        restore_backup(archive, tmp_path / "fresh")
        assert _titles(tmp_path / "fresh") == ["kept"]

    def test_links_and_unfinished_uploads_are_left_out(self, data, tmp_path):
        outside = tmp_path / "outside"
        outside.write_text("not ours")
        (data / "uploads" / "link.pdf").symlink_to(outside)
        (data / "uploads" / "half.part").write_bytes(b"%PDF-")
        with tarfile.open(create_backup(data)) as tar:
            assert sorted(tar.getnames()) == ["app.db", f"uploads/{PDF_NAME}"]

    def test_a_failure_leaves_no_archive_behind(self, data, monkeypatch):
        def fail(*args):
            raise OSError("disk full")

        monkeypatch.setattr("services.backup._add_uploads", fail)
        with pytest.raises(OSError):
            create_backup(data)
        assert list((data / "backups").iterdir()) == []

    def test_without_a_database(self, tmp_path):
        with pytest.raises(BackupError, match="no database"):
            create_backup(tmp_path)
        assert list(tmp_path.iterdir()) == []


class TestRestore:
    def test_into_an_empty_directory(self, data, tmp_path):
        fresh = tmp_path / "fresh"
        assert restore_backup(create_backup(data), fresh) is None
        assert _titles(fresh) == ["kept"]
        assert (fresh / "uploads" / PDF_NAME).read_bytes() == b"%PDF-kept"
        assert _mode(fresh / "app.db") == 0o600
        assert sorted(path.name for path in fresh.iterdir()) == ["app.db", "uploads"]

    def test_replaces_existing_data_but_keeps_a_copy(self, data, tmp_path):
        other = _make_data(tmp_path / "other", "newer")
        (other / "uploads" / "extra.pdf").write_bytes(b"%PDF-extra")
        (other / "app.db-journal").write_bytes(b"stale")
        (other / "backups").mkdir()

        replaced = restore_backup(create_backup(data), other)

        assert _titles(other) == ["kept"]
        assert [path.name for path in (other / "uploads").iterdir()] == [PDF_NAME]
        assert not (other / "app.db-journal").exists()
        assert (other / "backups").is_dir()
        assert replaced.parent == other and _mode(replaced) == 0o700
        assert (replaced / "uploads" / "extra.pdf").exists()
        assert (replaced / "app.db-journal").exists()

    @pytest.mark.parametrize(
        "name, kind",
        [
            ("../evil.txt", tarfile.REGTYPE),
            ("/tmp/evil.txt", tarfile.REGTYPE),
            ("uploads/../../evil.txt", tarfile.REGTYPE),
            ("uploads/..", tarfile.REGTYPE),
            ("uploads/sub/evil.pdf", tarfile.REGTYPE),
            ("backups/evil.txt", tarfile.REGTYPE),
            ("uploads/link.pdf", tarfile.SYMTYPE),
            ("uploads/hard.pdf", tarfile.LNKTYPE),
            ("uploads", tarfile.SYMTYPE),
            ("secret_key", tarfile.SYMTYPE),
            ("secret_key", tarfile.FIFOTYPE),
            ("uploads/device", tarfile.CHRTYPE),
            ("app.db", tarfile.REGTYPE),  # a second copy
        ],
    )
    def test_refuses_unsafe_members_and_changes_nothing(self, data, tmp_path, name, kind):
        archive = tmp_path / "bad.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(data / "app.db", arcname="app.db")
            member = tarfile.TarInfo(name)
            member.type = kind
            if kind == tarfile.REGTYPE:
                member.size = 2
                tar.addfile(member, io.BytesIO(b"hi"))
            else:
                member.linkname = "/etc/passwd"
                tar.addfile(member)
        target = _make_data(tmp_path / "target", "untouched")

        with pytest.raises(BackupError, match="refusing"):
            restore_backup(archive, target)

        assert _titles(target) == ["untouched"]
        assert sorted(path.name for path in target.iterdir()) == ["app.db", "secret_key", "uploads"]
        assert not list(tmp_path.rglob("evil*"))

    @pytest.mark.parametrize("content", [None, b"", b"not a database" * 100])
    def test_refuses_a_missing_or_foreign_database(self, tmp_path, content):
        archive = tmp_path / "bad.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            member = tarfile.TarInfo("secret_key" if content is None else "app.db")
            member.size = len(content or b"")
            tar.addfile(member, io.BytesIO(content or b""))
        with pytest.raises(BackupError):
            restore_backup(archive, tmp_path / "fresh")
        assert list((tmp_path / "fresh").iterdir()) == []

    def test_refuses_an_archive_cut_short_anywhere(self, data, tmp_path):
        content = create_backup(data).read_bytes()
        broken = tmp_path / "broken.tar.gz"
        for length in [*range(0, len(content), 7), len(content) - 1]:
            broken.write_bytes(content[:length])
            with pytest.raises(BackupError):
                restore_backup(broken, tmp_path / "fresh")
        assert list((tmp_path / "fresh").iterdir()) == []

    def test_refuses_a_damaged_archive(self, data, tmp_path):
        content = bytearray(create_backup(data).read_bytes())
        content[-8] ^= 1  # the stored checksum no longer matches
        broken = tmp_path / "broken.tar.gz"
        broken.write_bytes(content)
        with pytest.raises(BackupError):
            restore_backup(broken, tmp_path / "fresh")


class TestCommandLine:
    def _manage(self, data_dir: Path, *args: str, **kwargs) -> subprocess.CompletedProcess:
        env = {**os.environ, "DATA_DIR": str(data_dir), **kwargs.pop("env", {})}
        return subprocess.run(
            [sys.executable, "-m", "manage", *args],
            cwd=API_DIR, env=env, capture_output=True, **kwargs,
        )

    def test_backup_then_restore_from_stdin(self, data, tmp_path):
        made = self._manage(data, "backup")
        assert made.returncode == 0, made.stderr
        archive = Path(made.stdout.decode().strip())

        fresh = tmp_path / "fresh"
        done = self._manage(fresh, "restore", "-", input=archive.read_bytes())
        assert done.returncode == 0, done.stderr
        assert _titles(fresh) == ["kept"]

    def test_failures_exit_nonzero_with_a_plain_message(self, tmp_path):
        for args in (["backup"], ["restore", str(tmp_path / "missing.tar.gz")]):
            result = self._manage(tmp_path / "empty", *args)
            assert result.returncode == 1
            assert b"failed: " in result.stderr and b"Traceback" not in result.stderr

    def test_backup_refuses_a_database_it_would_miss(self, data):
        result = self._manage(data, "backup", env={"DATABASE_URL": "sqlite:////nowhere/else.db"})
        assert result.returncode == 1
        assert b"DATABASE_URL" in result.stderr
