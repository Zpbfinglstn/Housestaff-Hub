"""Operator commands. Run from api/: ``python -m manage <command>``."""

import argparse
import getpass
import sys

from container_user import become_app_user


def _read_password() -> str:
    """Prompt twice on a terminal; otherwise take one line from stdin."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("New password: ")
    if getpass.getpass("Repeat: ") != first:
        sys.exit("The passwords do not match.")
    return first


def set_password(args: argparse.Namespace) -> None:
    from database import SessionLocal, run_migrations
    from services import auth_service

    password = _read_password()
    run_migrations()
    with SessionLocal() as db:
        try:
            auth_service.set_password(db, args.role, password)
        except auth_service.PasswordRejected as error:
            sys.exit(f"Password not changed: it {error}.")
        login_on = auth_service.shared_login_on(db, args.role)
    print(f"The {args.role} password was changed; existing {args.role} sessions are signed out.")
    if not login_on:
        print("This shared login is switched off. A chief can turn it on again in the app.")


def seed_demo(args: argparse.Namespace) -> None:
    """Populate a fresh database with fictional demo data (spec: phase 7)."""
    from datetime import date

    from database import SessionLocal
    from services import seed_demo as seed_module
    from services.startup import run_startup

    run_startup()  # migrations, credentials, labels, settings, shift types
    today = date.fromisoformat(args.today) if args.today else None
    with SessionLocal() as db:
        try:
            summary = seed_module.seed_demo(db, today=today)
        except seed_module.SeedRefused as error:
            sys.exit(str(error))
    print(
        "Seeded demo data (fictional): "
        + ", ".join(f"{key}={value}" for key, value in summary.items())
    )


def backup(args: argparse.Namespace) -> None:
    import sqlite3

    from services.backup import BackupError, configured_data_dir, create_backup

    try:
        path = create_backup(configured_data_dir(), args.output)
    except (BackupError, OSError, sqlite3.Error) as error:
        sys.exit(f"Backup failed: {error}")
    print(path)


def restore(args: argparse.Namespace) -> None:
    from services.backup import BackupError, configured_data_dir, restore_backup

    archive = sys.stdin.buffer if args.file == "-" else args.file
    try:
        replaced = restore_backup(archive, configured_data_dir())
    except (BackupError, OSError) as error:
        sys.exit(f"Restore failed: {error}")
    print("Restored. The passwords are the ones in use when the backup was made; "
          "everyone has to sign in again.")
    if replaced:
        print(f"The data it replaced is in {replaced}; delete it once all is well.")


def reindex(args: argparse.Namespace) -> None:
    """Regenerate concept-search embeddings (python -m manage reindex).

    By default only articles without any vector are rebuilt — those added
    while SEMANTIC_SEARCH was off. ``--all`` rebuilds every article.
    """
    from crud.articles import regenerate_embeddings
    from database import SessionLocal, run_migrations
    from models import Article, Document
    from services.embedding_service import get_embedder

    if get_embedder() is None:
        sys.exit("Semantic search is off or no embedding model is available; "
                 "nothing was reindexed.")
    run_migrations()
    with SessionLocal() as db:
        articles = db.query(Article).all()
        if not args.all:
            embedded = {row[0] for row in db.query(Document.article_id)
                        .filter(Document.embedding.isnot(None)).distinct()}
            articles = [a for a in articles if str(a.id) not in embedded]
        done = 0
        for article in articles:
            if regenerate_embeddings(db, article):
                done += 1
    print(f"Reindexed {done} article(s)" + (" (all)" if args.all else "."))


def main() -> None:
    become_app_user()  # "docker compose exec" arrives as root
    parser = argparse.ArgumentParser(prog="python -m manage")
    commands = parser.add_subparsers(dest="command", required=True)

    command = commands.add_parser("set-password", help="change a role's shared password")
    command.add_argument("role", choices=["chief", "fellow"])
    command.set_defaults(run=set_password)

    command = commands.add_parser(
        "seed-demo", help="fill a fresh database with fictional demo data"
    )
    command.add_argument(
        "--today", metavar="ISO_DATE", default=None,
        help="pin the demo data to this date (default: the real today)",
    )
    command.set_defaults(run=seed_demo)

    command = commands.add_parser(
        "backup", help="write a timestamped .tar.gz of database and uploads"
    )
    command.add_argument(
        "--output", metavar="DIR", default=None,
        help="destination directory (default: DATA_DIR/backups)",
    )
    command.set_defaults(run=backup)

    command = commands.add_parser(
        "restore", help="replace the data with a backup (stop the app first)"
    )
    command.add_argument("file", help="path to a backup .tar.gz, or - to read it from stdin")
    command.set_defaults(run=restore)

    command = commands.add_parser(
        "reindex", help="regenerate concept-search embeddings for articles"
    )
    command.add_argument(
        "--all", action="store_true",
        help="rebuild every article, not only those without vectors",
    )
    command.set_defaults(run=reindex)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
