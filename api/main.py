import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from config import settings as app_settings
from crud.conferences import Refused
from routers import (
    accounts,
    ai,
    announcements,
    articles,
    audit,
    auth,
    backup,
    backup_download,
    call,
    call_months,
    call_pools,
    call_rules,
    conferences,
    dashboard,
    demo,
    documents,
    events,
    fellows,
    files,
    feed,
    labels,
    paybacks,
    presentations,
    projects,
    requests,
    resources,
    rotations,
    search,
    settings,
)
from services import backup_download as backup_files
from services import conference_upkeep, log_redaction, storage
from services import demo as demo_mode
from services.access_policy import (
    AccessPolicyMiddleware,
    SecurityHeadersMiddleware,
    docs_enabled,
    require_policy_ran,
)
from services.phi_guard import PhiViolation
from services.spa import mount_spa
from services.startup import run_startup
from version import VERSION

# Everything here requires a session, and is read-only for fellows, unless
# services/access_policy.py says otherwise.
API_ROUTERS = [
    ("/api/auth", auth.router),
    ("/api/accounts", accounts.router),
    ("/api/articles", articles.router),
    ("/api/articles", ai.summaries_router),
    ("/api/schedule", presentations.router),
    ("/api/search", search.router),
    ("/api/files", files.router),
    ("/api/documents", documents.router),
    ("/api/fellows", fellows.router),
    ("/api/labels", labels.router),
    ("/api/settings", ai.settings_router),  # these two before the next one, which has /{key}
    ("/api/settings", backup_download.router),
    ("/api/settings", settings.router),
    ("/api/rotations", rotations.router),
    ("/api/projects", projects.router),
    ("/api/call", call.router),
    ("/api/call", call_pools.router),
    ("/api/call", call_rules.router),
    ("/api/call", call_months.router),
    ("/api/call", paybacks.router),
    ("/api/call", backup.router),
    ("/api/time-off", requests.time_off_router),
    ("/api/swaps", requests.swap_router),
    ("/api/audit", audit.router),
    ("/api/conferences", conferences.router),
    # The first version's view of conferences, like /api/schedule above.
    ("/api/events", events.router),
    ("/api/announcements", announcements.router),
    ("/api/resources", resources.router),
    ("/api/dashboard", dashboard.router),
    ("/api/feed", feed.router),
    ("/api/demo", demo.router),
]


@asynccontextmanager
async def _lifespan(app: FastAPI):
    run_startup()
    # Not in run_startup: "manage" runs that beside the app.
    demo_mode.remove_old()
    backup_files.remove_old(storage.data_dir())
    upkeep = asyncio.create_task(conference_upkeep.every_day())
    yield
    upkeep.cancel()
    backup_files.stop()


async def _validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """422 without echoing what was submitted (it may be a password)."""
    detail = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


async def _phi_violation(request: Request, error: PhiViolation) -> JSONResponse:
    """422 naming the PHI rule; the message never echoes the matched text."""
    return JSONResponse({"detail": str(error)}, status_code=422)


async def _refused(request: Request, error: Refused) -> JSONResponse:
    """A conference change that is not possible; the message says why."""
    return JSONResponse({"detail": error.detail}, status_code=error.status)


async def _conflict(request: Request, error: IntegrityError) -> JSONResponse:
    """A database rule refused the change (duplicate, or a required value missing)."""
    return JSONResponse(
        {"detail": "That conflicts with existing data, or a required value is missing"},
        status_code=409,
    )


async def _changed_meanwhile(request: Request, error: StaleDataError) -> JSONResponse:
    """The row changed after this request read it (a double click, a second chief)."""
    return JSONResponse(
        {"detail": "This was changed a moment ago. Look at the current state and try again"},
        status_code=409,
    )


async def _bad_characters(request: Request, error: UnicodeEncodeError) -> JSONResponse:
    return JSONResponse({"detail": "The text has characters that cannot be stored"}, status_code=422)


def health():
    return {"status": "ok"}


def create_app() -> FastAPI:
    docs = docs_enabled()
    # The public feed is addressed by token; keep it out of uvicorn's access log.
    log_redaction.install()
    app = FastAPI(
        title="Housestaff Hub API",
        version=VERSION,
        lifespan=_lifespan,
        openapi_url="/openapi.json" if docs else None,
        dependencies=[Depends(require_policy_ran)],
    )
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(PhiViolation, _phi_violation)
    app.add_exception_handler(Refused, _refused)
    app.add_exception_handler(IntegrityError, _conflict)
    app.add_exception_handler(StaleDataError, _changed_meanwhile)
    app.add_exception_handler(UnicodeEncodeError, _bad_characters)
    # Last added runs first: headers wrap the policy, the policy wraps the app.
    app.add_middleware(AccessPolicyMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    for prefix, router in API_ROUTERS:
        app.include_router(router, prefix=prefix, tags=[prefix.rsplit("/", 1)[1]])
    app.get("/health")(health)
    if app_settings.STATIC_DIR:
        mount_spa(app, app_settings.STATIC_DIR)
    return app


app = create_app()
