# Development

FastAPI and SQLite in `api/`, React and Vite in `frontend/`. You need Python 3.12
and Node 26 on Linux or macOS (on Windows, use WSL). No Docker or database server.

## Run it

API, on port 8010:

```bash
cd api
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock -r requirements-dev.txt

export APP_ENV=development
.venv/bin/python -m uvicorn main:app --reload --port 8010
```

Frontend, in a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>; it forwards `/api` to port 8010. The API's own
documentation is at <http://localhost:8010/docs>, in development mode only.

Data goes to `api/data` (ignored by Git), or to `DATA_DIR` if set. The first visit
asks you to choose the passwords. For fictional data, run
`.venv/bin/python -m manage seed-demo` in `api/` while the app is still empty: it refuses
once there are people, articles, documents, projects, announcements or shifts.

Concept search downloads its model (about 65 MB) on first use. Set
`SEMANTIC_SEARCH=false` to avoid that.

## Test

```bash
cd api
HF_HUB_OFFLINE=1 .venv/bin/python -m pytest tests/ -q -p no:cacheprovider
```

The tests take several minutes, use a temporary data folder and never download a model. For
the frontend, `npm run build` must succeed. CI (`.github/workflows/ci.yml`) runs both, and
also starts `docker-compose.yml` with no settings at all, completes first-run setup and makes
a backup.

## Layout

| Path | Contents |
| --- | --- |
| `api/main.py` | The list of API sections |
| `api/config.py` | Environment variables and their defaults |
| `api/container_user.py` | The image's entrypoint: hands the data folder to the app's user, then drops root. `manage` calls it too, for `docker compose exec` |
| `api/routers/`, `api/crud/` | Endpoints; database access |
| `api/services/access_policy.py` | Who may call what. New routes require sign-in, and are read-only for fellows, unless listed here. `FELLOW_WRITE_SETTINGS` names the ones a chief has to switch on first |
| `api/services/drafts.py` | Hides draft call months from everyone but the chief, on every database read. A new table with call dates must be added there |
| `api/services/clock.py` | What day it is in the program's time zone (`TZ`). Use `clock.today()`, and `todayISO()` in the frontend; a test refuses `date.today()` |
| `api/services/phi_guard.py` | Patient-information rules |
| `api/services/call_logic.py`, `call_rules.py` | Auto-fill, equity tally and rotation rules; no database access. `call_context.py` loads their input |
| `api/services/call_pools.py`, `api/crud/call_pools.py` | Trainee groups and who may take which shift type, judged on the date of the shift. Without rules auto-fill must answer exactly as before: `tests/test_call_unchanged.py` |
| `api/crud/conferences.py`, `conference_push.py` | Conference series and sessions; push back and its undo |
| `api/services/conference_dates.py`, `conference_fairness.py` | Which dates a rule gives; whose turn it is. No database access |
| `api/services/conference_access.py` | Which session fields trainees may change |
| `api/services/caller.py` | Who is calling. `require_own` keeps a trainee with an own login to their own things; a new trainee write must be listed in `tests/test_accounts.py` |
| `api/services/auth_service.py` | Password hashing (Argon2id), sessions, sign-in limits |
| `api/services/password_rules.py`, `common_passwords.txt` | Which passwords are too easy to guess. Add words to the list |
| `api/crud/accounts.py` | Own logins: one-time codes, reset, switching off |
| `api/services/people.py` | Who is a trainee, and at which level on a given day. Levels are computed, never updated by a job. The only place that decides by training year |
| `api/crud/presentations.py` | `/api/schedule` and `/api/events`, the first version's view of conferences |
| `api/data_specialties/`, `api/services/specialty_sets.py` | Starter labels and their keywords for every ACGME specialty. To change a set, edit the JSON; `tests/test_specialty_sets.py` says what a set must look like |
| `api/services/pdf_worker.py` | Reads uploaded PDFs in a separate, limited process |
| `api/services/pdf_reader.py`, `pdf_extractor.py` | What that process asks PDFium; how title, abstract and DOI are found. Never import them in the app itself: PDFium must not run in several threads |
| `api/services/text_pdf.py` | Writes the sample PDFs of the demo, without a library |
| `api/services/storage.py` | Where files are kept. Every path comes from its `data_dir()`; do not use `settings.DATA_DIR` elsewhere |
| `api/services/demo.py`, `api/routers/demo.py` | Demo Mode: a database and folders for one session, and what is refused in it. Open the database with `SessionLocal` and find files with `storage`, and new code is separated by itself. Anything kept in memory for the whole app is not: refuse its change in `refusal()` |
| `api/services/seed_demo.py` | The fictional data of Demo Mode and `manage seed-demo`. A new page needs something here |
| `api/services/upload_limits.py` | Largest file, total storage and free disk, for the library and Documents |
| `api/routers/documents.py`, `api/crud/documents.py` | The Documents page: upload, files on hold, folders |
| `api/services/document_check.py`, `document_text.py` | The patient-information check of documents: the limited process, and how each file type is read |
| `api/services/ai_client.py` | The only code that talks to an AI provider. `outbound_allowed()` switches all of it off |
| `api/services/ai_providers.py` | The providers in Settings: address, sign-in, set-up steps. Check a change against the provider's own documentation |
| `api/services/ai_config.py`, `ai_summaries.py`, `auto_labeler.py` | Which provider is in use and where its key is kept; summaries; labels |
| `api/tests/fake_ai.py` | A provider for tests. `python tests/fake_ai.py 8099` in `api/` runs it for a look at the screens |
| `api/services/backup.py`, `api/manage.py` | Backup and restore; operator commands |
| `api/services/backup_download.py`, `api/routers/backup_download.py` | "Download backup" in Settings: the same archive, made while it is sent |
| `api/version.py` | The version shown in the sidebar. Change it together with `frontend/package.json`; a test compares them |
| `api/models.py`, `api/alembic/` | Schema and migrations |
| `frontend/src/lib/changeLog.js` | Plain words for the change log. Add new record types here |
| `frontend/src/pages/`, `components/` | Screens; shared controls are in `components/ui/` |

## Common changes

**The database schema:** people run this app, so never edit an existing Alembic revision,
or their data will not upgrade. Add a new one: edit `api/models.py`, start the app once so
that the local database is current, then run this in `api/` and review the new file. A test
fails if models and migrations differ.

```bash
.venv/bin/python -m alembic revision --autogenerate -m "what changed"
```

The tables `presentations` and `events` belong to the first version. Their rows were
copied into the conference tables and stay as a fallback (`LEGACY_TABLES` in
`api/models.py`). Do not read or write them; the test suite fails if the app does.

**A free-text field:** use `StrictText` (or `IdentifierText` for published material)
in `api/schemas.py`, so the patient-information check applies. A test fails for any
request field that accepts an identifier.

**A Python package:** `requirements.txt` lists direct dependencies;
`requirements.lock` is what the image installs. Edit the first, then regenerate the
second with Python 3.12 on Linux x86-64:

```bash
cd api
python3.12 -m venv /tmp/lock
/tmp/lock/bin/pip install -r requirements.txt
/tmp/lock/bin/pip freeze > requirements.lock
```

Take only packages with a permissive license (MIT, BSD, Apache-2.0 and the like, no GPL or
AGPL), and add new ones to [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md), also those
of the frontend. A test compares the Python list with the lock file.

## Check for known vulnerabilities

```bash
pip-audit -s osv -r api/requirements.lock --no-deps --disable-pip    # pip install pip-audit
cd frontend && npm audit
```

Accepted findings are listed in [SECURITY.md](SECURITY.md#known-findings).
