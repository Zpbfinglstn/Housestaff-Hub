"""Central access policy: every request passes through here before routing.

Deny by default. A route needs a valid session unless it is listed in
``PUBLIC_ROUTES``, and a fellow may only write through ``FELLOW_WRITE_ROUTES``.
New routers are therefore protected without doing anything; opening a write to
fellows is one added line below. Entries are ``(METHOD, full route template)``.
"""

import logging

from fastapi import HTTPException, Request
from fastapi.routing import RouteContext, iter_route_contexts
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from config import settings
from crud import settings as crud_settings
from database import SessionLocal
from services import auth_service, demo, storage, upload_limits
from services import drafts  # noqa: F401 - hides draft months from all but the chief
from services.audit import current_actor_role, current_caller
from services.caller import Caller, request_caller
from services.log_redaction import redact
from services.throttle import SlidingWindow
from services.upload_limits import disk_is_low

logger = logging.getLogger(__name__)

# Catch-all that serves the built frontend; exists only when STATIC_DIR is set.
SPA_ROUTE = "/{spa_path:path}"

PUBLIC_ROUTES = frozenset({
    ("GET", "/health"),
    ("GET", SPA_ROUTE),
    ("POST", "/api/auth/login"),
    # First-run setup: refuses once passwords exist, and after a time limit.
    ("GET", "/api/auth/setup"),
    ("POST", "/api/auth/setup"),
    ("POST", "/api/auth/logout"),
    # Which kinds of login the sign-in page has to offer; names nobody.
    ("GET", "/api/auth/methods"),
    # The specialties the setup page offers: a fixed list that comes with the app.
    ("GET", "/api/labels/starter-sets"),
    # One-time codes for an own login: unguessable, throttled like sign-in.
    ("POST", "/api/auth/invite/check"),
    ("POST", "/api/auth/invite/accept"),
    # The calendar feed: public by design, guarded by an unguessable token.
    ("GET", "/api/feed/{token}.ics"),
})

# Whoever adds a route here: does what it changes belong to one person? Then the
# handler calls ``caller.require_own``, for trainees with an own login. The table
# in tests/test_accounts.py has to list it either way.
FELLOW_WRITE_ROUTES = frozenset({
    # Their own password. The handler refuses it for the shared login.
    ("POST", "/api/auth/password"),
    # Articles: create/edit, PDF upload, add/remove labels
    ("PUT", "/api/articles/{article_id}"),
    ("POST", "/api/articles/upload"),
    ("POST", "/api/articles/{article_id}/labels"),
    ("DELETE", "/api/articles/{article_id}/labels/{label_id}"),
    # Asks for an AI summary, unless the chief switched that off. Limited in
    # services/ai_summaries.py, because each one may cost money.
    ("POST", "/api/articles/{article_id}/summaries"),
    # Conference sessions: only the fields the series opens to trainees, checked
    # by services/conference_access.py. /api/schedule is the older way in.
    ("POST", "/api/conferences/sessions"),
    ("PUT", "/api/conferences/sessions/{session_id}"),
    ("POST", "/api/schedule"),
    ("PUT", "/api/schedule/{presentation_id}"),
    # Projects and tasks: create/update/delete/move
    ("POST", "/api/projects"),
    ("PUT", "/api/projects/{project_id}"),
    ("DELETE", "/api/projects/{project_id}"),
    ("PUT", "/api/projects/{project_id}/contributors"),
    ("POST", "/api/projects/{project_id}/move"),
    ("POST", "/api/projects/{project_id}/tasks"),
    ("PUT", "/api/projects/{project_id}/tasks/order"),
    ("PUT", "/api/projects/{project_id}/tasks/{task_id}"),
    ("DELETE", "/api/projects/{project_id}/tasks/{task_id}"),
    # Time-off and swap requests: create and cancel only; deciding is chief-only.
    ("POST", "/api/time-off"),
    ("POST", "/api/time-off/{request_id}/cancel"),
    ("POST", "/api/swaps"),
    ("POST", "/api/swaps/{request_id}/cancel"),
    # Rather-not dates: a wish, capped per fellow, that never changes fairness.
    ("POST", "/api/call/preferences"),
    ("DELETE", "/api/call/preferences/{preference_id}"),
    # Documents: upload only, and only while the chief allows it (see below).
    ("POST", "/api/documents/files"),
})
# Of these, the ones a chief has to switch on first: the setting that does it.
FELLOW_WRITE_SETTINGS = {
    ("POST", "/api/documents/files"): "trainee_document_uploads",
}

# Routes that take a file as large as the chief allows in Settings.
LARGE_UPLOAD_ROUTES = frozenset({
    ("POST", "/api/articles/upload"),
    ("POST", "/api/documents/files"),
})
# These take a CSV file of at most 2 MB, whatever the setting.
CSV_UPLOAD_ROUTES = frozenset({
    ("POST", "/api/call/import"),
    ("POST", "/api/rotations/upload"),
})
UPLOAD_ROUTES = LARGE_UPLOAD_ROUTES | CSV_UPLOAD_ROUTES

# Reads under these prefixes are chief-only too.
CHIEF_ONLY_READS = ("/api/settings", "/api/audit", "/api/accounts")

# Individual chief-only reads under a shared prefix: the swap preview and the
# payback options feed a chief's decision, so they stay with the decision. The
# month list says which months are still drafts.
CHIEF_ONLY_GET_ROUTES = frozenset({
    ("GET", "/api/call/months"),
    ("GET", "/api/swaps/{request_id}/preview"),
    ("GET", "/api/call/paybacks/{payback_id}/options"),
    ("GET", "/api/conferences/series/{series_id}/push-backs"),
})

CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "housestaff-hub"

DOCS_ROUTES = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})

_MB = 1024 * 1024
# Login and logout are reachable by anyone and are held in memory: keep them tiny.
_PUBLIC_BODY_LIMIT = 16 * 1024
_JSON_BODY_LIMIT = 1 * _MB
_CSV_BODY_LIMIT = 5 * _MB
# What a form adds around the file in it.
_FORM_ALLOWANCE = 1 * _MB
_DISK_CHECK = 16 * _MB

# The fellow password is widely known, so what one address can do with it is
# bounded, and so is what one own login can do. Generous: a whole program may sit
# behind one hospital address.
fellow_writes = SlidingWindow(limit=300, window=60)
fellow_uploads = SlidingWindow(limit=30, window=600)

_CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'none'"
)


def docs_enabled() -> bool:
    return settings.APP_ENV == "development"


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _is_public(method: str, path: str, template: str | None) -> bool:
    if docs_enabled() and method == "GET" and template in DOCS_ROUTES:
        return True
    if template is None:
        return not _under(path, "/api")  # plain 404 outside the API
    if (method, template) not in PUBLIC_ROUTES:
        return False
    # The frontend catch-all also matches unknown /api paths; those stay private.
    return template != SPA_ROUTE or not _under(path, "/api")


def _resolve(scope: Scope) -> RouteContext | None:
    """The route Starlette will dispatch to: first full match, else first partial."""
    partial = None
    for route in iter_route_contexts(scope["app"].routes):
        match, _ = route.matches(dict(scope))
        if match is Match.FULL:
            return route
        if match is Match.PARTIAL and partial is None:
            partial = route
    return partial


def _session_caller(token: str | None) -> Caller | None:
    if not token:
        return None
    with SessionLocal() as db:
        return auth_service.session_caller(db, token)


def _switched_on(setting: str) -> bool:
    with SessionLocal() as db:
        return crud_settings.get_value(db, setting) is True


def _upload_limits() -> tuple[upload_limits.Limits, int]:
    """The chief's limits as of now, and the disk space uploads may use."""
    with SessionLocal() as db:
        return upload_limits.current(db), upload_limits.disk_free()


def request_role(request: Request) -> str | None:
    """Role of the signed-in caller, as established by the policy."""
    return request_caller(request).role


def require_policy_ran(request: Request) -> None:
    """App-wide dependency: fail closed if the policy judged another endpoint.

    The policy resolves the route itself, ahead of the framework. Should the
    middleware be missing, or the two ever disagree, nothing is served.
    """
    judged = getattr(request.state, "policy_endpoint", None)
    if judged is None or judged is not request.scope.get("endpoint"):
        logger.error("access policy did not cover %s %s", request.method, redact(request.url.path))
        raise HTTPException(status_code=403, detail="Forbidden")


class AccessPolicyMiddleware:
    """Session, CSRF header, role and body-size checks, before any body is read."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # the app has no websockets
            await send({"type": "websocket.close", "code": 1008})
            return

        async def refuse(status: int, detail: str, headers: dict | None = None) -> None:
            await JSONResponse({"detail": detail}, status, headers)(scope, receive, send)

        method, path = scope["method"], scope["path"]
        route = _resolve(scope)
        template = route.path if route else None
        public = _is_public(method, path, template)
        caller = Caller()

        if not public:
            token = Request(scope).cookies.get(auth_service.SESSION_COOKIE)
            # Always against the real data: a request can start inside the demo of the
            # one before it on the same connection, whose context the server copies.
            with storage.use_demo(None):
                caller = await run_in_threadpool(_session_caller, token)
            if caller is None:
                return await refuse(401, "Not authenticated")
        role = caller.role
        if method != "GET" and Request(scope).headers.get(CSRF_HEADER) != CSRF_VALUE:
            return await refuse(403, f"Missing or invalid {CSRF_HEADER} header")

        # From here on the request sees the demo's data or the real data, never both.
        in_demo = caller.demo is not None and (method, template) not in demo.REAL_ROUTES
        if in_demo and not demo.exists(caller.demo):
            return await refuse(409, "The demo has ended", {demo.HEADER: "ended"})
        shown = Request(scope).headers.get(demo.HEADER)
        if not public and shown and (shown == "on") != (caller.demo is not None) and (
                (method, template) not in demo.ANY_PAGE):
            return await refuse(409, "Demo Mode was switched on or off in another tab. Nothing was "
                                     "saved; this page has to reload", {demo.HEADER: "changed"})
        if in_demo:
            if refused := demo.refusal(method, path):
                return await refuse(403, refused)
            caller = Caller(role, demo=caller.demo)  # the person is not in the sample data
        with storage.use_demo(caller.demo if in_demo else None):
            await self._serve(scope, receive, send, refuse, caller, route, public)

    async def _serve(self, scope: Scope, receive: Receive, send: Send, refuse, caller: Caller,
                     route: RouteContext | None, public: bool) -> None:
        """Role and size, then the route itself."""
        method, path, role = scope["method"], scope["path"], caller.role
        template = route.path if route else None
        if role is not None and role != auth_service.CHIEF:
            if method != "GET":
                allowed = (method, template) in FELLOW_WRITE_ROUTES
                setting = FELLOW_WRITE_SETTINGS.get((method, template))
                if allowed and setting:
                    allowed = await run_in_threadpool(_switched_on, setting)
            else:
                allowed = not any(
                    _under(path, prefix) for prefix in CHIEF_ONLY_READS
                ) and (method, template) not in CHIEF_ONLY_GET_ROUTES
            if not allowed:
                return await refuse(403, "Only a chief can do this")
            if method != "GET":
                # An own login has its own allowance: a hospital shares one address,
                # and one person could otherwise use up everybody's.
                client = caller.account_id or auth_service.client_key(
                    (scope.get("client") or [None])[0])
                window = fellow_uploads if (method, template) in UPLOAD_ROUTES else fellow_writes
                if not window.allow(client):
                    return await refuse(429, "Too many changes. Try again in a few minutes")
                if disk_is_low():
                    return await refuse(507, "The server is almost out of disk space. Tell the chief")

        limit = _PUBLIC_BODY_LIMIT if public else _JSON_BODY_LIMIT
        too_large = HTTPException(status_code=413, detail="Request body too large")
        declared = Request(scope).headers.get("content-length", "")
        size = int(declared) if declared.isdecimal() else 0
        if (method, template) in CSV_UPLOAD_ROUTES:
            limit = _CSV_BODY_LIMIT
        elif (method, template) in LARGE_UPLOAD_ROUTES:
            limits, free = await run_in_threadpool(_upload_limits)
            limit = limits.file_bytes + _FORM_ALLOWANCE
            too_large = upload_limits.too_large(limits)
            if limit >= size > free:
                return await refuse(507, upload_limits.NO_DISK_SPACE)
        if size > limit:
            return await refuse(too_large.status_code, too_large.detail)
        received, next_check = 0, _DISK_CHECK

        async def limited_receive() -> Message:
            nonlocal received, next_check
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise too_large
            if received >= next_check:
                # Several large uploads may arrive together, each after its own check.
                next_check += _DISK_CHECK
                if disk_is_low():
                    raise HTTPException(status_code=507, detail=upload_limits.NO_DISK_SPACE)
            return message

        state = scope.setdefault("state", {})
        state["caller"] = caller
        state["policy_endpoint"] = route.endpoint if route else None
        actor = current_actor_role.set(role or "anonymous")
        person = current_caller.set(caller)
        try:
            await self.app(scope, limited_receive, send)
        finally:
            current_caller.reset(person)
            current_actor_role.reset(actor)


class SecurityHeadersMiddleware:
    """Outermost layer: response headers, and generic bodies for crashes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                # Swagger/ReDoc load a CDN; they exist only in development.
                if not (docs_enabled() and path in DOCS_ROUTES):
                    headers["Content-Security-Policy"] = _CSP
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Permissions-Policy"] = (
                    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
                )
                if auth_service.wants_secure_cookie(
                    scope.get("scheme", "http"), Headers(scope=scope)
                ):
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                if _under(path, "/api"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            logger.exception("unhandled error on %s %s", scope["method"], redact(path))
            if started:
                raise
            response = JSONResponse({"detail": "Internal server error"}, status_code=500)
            await response(scope, receive, send_with_headers)
