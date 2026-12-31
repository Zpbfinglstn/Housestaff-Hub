import asyncio
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from config import settings as app_settings
from crud import accounts as crud_accounts
from crud import fellows as crud_fellows
from crud import labels as crud_labels
from crud import settings as crud_settings
from database import get_db
from models import Account
from schemas import (
    AuthMethodsResponse,
    InviteAcceptRequest,
    InviteCheckRequest,
    InviteCheckResponse,
    LoginRequest,
    LogoutResponse,
    OwnPasswordRequest,
    SessionResponse,
    SetupRequest,
    SetupStatusResponse,
)
from services import auth_service
from services.audit import record_change
from services.caller import Caller, request_caller
from services.throttle import SlidingWindow

router = APIRouter()

# A new password that equals a shared one is refused, which confirms a guess. So
# few changes per login that nobody finds the shared password that way.
own_password_changes = SlidingWindow(limit=10, window=3600)


def _session_response(db: Session, caller: Caller) -> SessionResponse:
    return SessionResponse(
        role=caller.role,
        program_name=crud_settings.get_value(db, "program_name"),
        # Presenter options for the calendar: fellows only. Residents and
        # attendings share the people registry but do not present.
        fellow_options=[f.name for f in crud_fellows.list_fellows(db, role="fellow")],
        time_zone=app_settings.TZ,
        academic_year_start_month=crud_settings.get_value(db, "academic_year_start_month"),
        trainee_word=crud_settings.get_value(db, "trainee_word"),
        person_id=caller.person_id,
        person_name=caller.name,
        demo=caller.demo is not None,
        demo_available=(caller.role == auth_service.CHIEF and caller.demo is None
                        and crud_settings.get_value(db, "demo_mode_button")),
    )


def _sign_in(db: Session, account: Account, request: Request, response: Response) -> SessionResponse:
    auth_service.set_session_cookie(response, db, account.role, request, account)
    return _session_response(db, auth_service.caller_of(account))


# ── Waiting for a password check ──────────────────────
# Hashing is slow on purpose and two run at a time. Requests that wait for it inside
# a route each keep a thread and a database connection, so a hundred wrong passwords
# stopped every page of the app for half a minute. They wait here instead, where that
# costs nothing. Visitors who signed in before have a line of their own, as in the
# limiter, so strangers cannot keep them waiting.
_TURNS = 2
# By event loop, because a semaphore belongs to one. The server has a single one.
_lines: WeakKeyDictionary = WeakKeyDictionary()


def _client(request: Request) -> str:
    return auth_service.client_key(request.client.host if request.client else None)


async def _wait_for_turn(request: Request):
    lines = _lines.setdefault(
        asyncio.get_running_loop(), {known: asyncio.Semaphore(_TURNS) for known in (True, False)})
    known = (request_caller(request).role is not None
             or auth_service.login_limiter.knows(_client(request)))
    async with lines[known]:
        yield


# For every route that checks or sets a password. It runs once the body has arrived,
# so a slow sender holds no turn, and ends with the route, before the answer is sent.
password_turn = Depends(_wait_for_turn, scope="function")


def reserve_password_attempt(request: Request):
    """Book a password check with the limiter; 429 when over the limit."""
    try:
        return auth_service.login_limiter.reserve(_client(request))
    except auth_service.RateLimited as error:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Try again in a few minutes.",
            headers={"Retry-After": str(error.retry_after)},
        )


def confirm_chief_password(request: Request, db: Session, password: str) -> None:
    """403 unless it is the password this chief signed in with: the shared one, or
    that of their own login. Wrong ones count like failed sign-ins."""
    attempt = reserve_password_attempt(request)
    account_id = request_caller(request).account_id
    if account_id is not None:
        stored = crud_accounts.get_account(db, account_id).password_hash or ""
        if not auth_service.verify_password(password, stored):
            raise HTTPException(status_code=403, detail="Your current password is not correct")
    else:
        found = auth_service.authenticate(db, password)
        if found is None or found.role != auth_service.CHIEF:
            raise HTTPException(status_code=403, detail="The current chief password is not correct")
    auth_service.login_limiter.release(attempt)


@router.get("/methods", response_model=AuthMethodsResponse)
def sign_in_methods(db: Session = Depends(get_db)):
    """What the sign-in page has to offer. Public."""
    return AuthMethodsResponse(
        own_logins=db.query(Account.id).filter(Account.active.is_(True)).first() is not None,
        shared_fellow_login=auth_service.shared_login_on(db, auth_service.FELLOW),
        trainee_word=crud_settings.get_value(db, "trainee_word"))


@router.post("/login", response_model=SessionResponse, dependencies=[password_turn])
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    attempt = reserve_password_attempt(request)
    client = {"client": attempt[1]}
    name = (body.name or "").strip()
    found = (auth_service.authenticate_person(db, name, body.password) if name
             else auth_service.authenticate(db, body.password))
    if found is None:
        # Never what was typed: people type passwords into the wrong field.
        meant = auth_service.account_named(db, name) if name else None
        record_change(db, "auth", "login_failed",
                      after={**client, "fellow_id": meant.fellow_id} if meant else client)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    auth_service.login_limiter.release(attempt)
    role, version, account = found
    caller = auth_service.caller_of(account) if account else Caller(role)
    record_change(db, "auth", "login", entity_id=role, after=client, actor=caller)
    auth_service.set_session_cookie(response, db, role, request, account, version)
    return _session_response(db, caller)


# ── One-time codes ────────────────────────────────────
@router.post("/invite/check", response_model=InviteCheckResponse)
def check_invite(body: InviteCheckRequest, request: Request, db: Session = Depends(get_db)):
    """Whose code this is, for the page that asks for a password. Uses nothing up."""
    attempt = reserve_password_attempt(request)
    account = crud_accounts.find_invite(db, body.code)
    auth_service.login_limiter.release(attempt)
    return InviteCheckResponse(
        name=account.person.name, program_name=crud_settings.get_value(db, "program_name"),
        expires_at=account.invite_expires_at)


@router.post("/invite/accept", response_model=SessionResponse, dependencies=[password_turn])
def accept_invite(body: InviteAcceptRequest, request: Request, response: Response,
                  db: Session = Depends(get_db)):
    """Choose a password with a one-time code, and sign in."""
    attempt = reserve_password_attempt(request)
    try:
        account = crud_accounts.accept(db, body.code, body.password)
    except auth_service.PasswordRejected as error:
        auth_service.login_limiter.release(attempt)  # the code was right
        raise HTTPException(status_code=422, detail=f"The password {error}")
    auth_service.login_limiter.release(attempt)
    return _sign_in(db, account, request, response)


@router.post("/password", response_model=SessionResponse, dependencies=[password_turn])
def change_own_password(body: OwnPasswordRequest, request: Request, response: Response,
                        db: Session = Depends(get_db)):
    """For people with an own login. The shared passwords are in the settings."""
    caller = request_caller(request)
    if caller.account_id is None:
        raise HTTPException(status_code=403, detail="Only for people with their own login")
    attempt = reserve_password_attempt(request)
    account = crud_accounts.get_account(db, caller.account_id)
    if not auth_service.verify_password(body.current_password, account.password_hash or ""):
        raise HTTPException(status_code=403, detail="Your current password is not correct")
    auth_service.login_limiter.release(attempt)
    try:
        # A short or common one is no guess at a shared password.
        auth_service.check_password_policy(db, body.new_password, account.person.name)
        if not own_password_changes.allow(account.id):
            raise HTTPException(
                status_code=429, detail="Too many password changes. Try again in an hour")
        crud_accounts.change_password(db, account, body.new_password)
    except auth_service.PasswordRejected as error:
        raise HTTPException(status_code=422, detail=f"The new password {error}")
    return _sign_in(db, account, request, response)  # its other sessions have ended


# ── First-run setup ───────────────────────────────────
@router.get("/setup", response_model=SetupStatusResponse)
def setup_status(db: Session = Depends(get_db)):
    """Whether this install still needs its passwords. Public."""
    needed = auth_service.needs_setup(db)
    return SetupStatusResponse(needed=needed, open=needed and auth_service.setup_window_open())


@router.post("/setup", response_model=SessionResponse, status_code=201, dependencies=[password_turn])
def first_run_setup(
    body: SetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Choose the two passwords and the time zone on a new install, then sign in as chief."""
    already = HTTPException(status_code=409, detail="This app is already set up. Sign in instead.")
    if not auth_service.needs_setup(db):
        raise already
    if not auth_service.setup_window_open():
        raise HTTPException(
            status_code=403, detail="Setup has closed. Restart the app, then reload this page."
        )
    try:
        zone = crud_settings.normalize("time_zone", body.time_zone)
        auth_service.create_first_passwords(db, body.chief_password, body.fellow_password)
    except auth_service.AlreadySetUp:
        raise already
    except ValueError as error:  # includes PasswordRejected
        raise HTTPException(status_code=422, detail=str(error))
    crud_settings.set_setting(db, "time_zone", zone)
    crud_settings.set_setting(db, "trainee_word", crud_settings.normalize("trainee_word", body.trainee_word))
    crud_labels.apply_starter_set(db, body.starter_set)
    app_settings.TZ = zone
    record_change(db, "auth", "setup", actor_role="chief")
    auth_service.set_session_cookie(response, db, "chief", request)
    return _session_response(db, Caller("chief"))


@router.post("/logout", response_model=LogoutResponse)
def logout(request: Request, response: Response):
    auth_service.clear_session_cookie(response, request)
    return LogoutResponse(message="Logged out")


@router.get("/verify", response_model=SessionResponse)
def verify(request: Request, db: Session = Depends(get_db)):
    """Describe the current session (the access policy has already checked it)."""
    return _session_response(db, request_caller(request))
