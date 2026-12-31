"""Passwords, session tokens and login throttling.

There are two roles, ``chief`` and ``fellow``, each with one shared password.
People may also have a login of their own (``crud/accounts.py``), with one of
the two roles. The chief can switch the shared fellow login off. The shared
chief login always works, and ``manage set-password chief`` resets it, so nobody
can lock everybody out.

A session is a signed cookie carrying the role, the account if it is somebody's
own login, and the ``token_version`` of the credential. Raising the version ends
every session opened before.
"""

import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import tempfile
import threading
import time
import unicodedata
from collections import deque
from dataclasses import replace
from datetime import datetime
from typing import NamedTuple

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Request, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.datastructures import Headers

from config import settings
from crud import settings as crud_settings
from models import Account, AuthCredential
from services import password_rules, storage
from services.caller import CHIEF, FELLOW, Caller

logger = logging.getLogger(__name__)

ROLES = (CHIEF, FELLOW)

SESSION_COOKIE = "session"
SESSION_SECONDS = {CHIEF: 12 * 3600, FELLOW: 7 * 24 * 3600}

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
_BANNED_FRAGMENTS = ("password", "changeme", "journalclub", "housestaff")
_MIN_SECRET_LENGTH = 32

# Argon2id with 64 MiB and 3 passes: the memory and passes RFC 9106 recommends where
# memory is short, and over three times the memory of OWASP's minimum (19 MiB, 2
# passes). One lane, because the server checks one password on one core.
HASHER = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=1, hash_len=32, salt_len=16)
# (N, r, p) of the hashes before Argon2id. Those are only checked, see _renew_hash.
SCRYPT_COST = (2**15, 8, 3)


class StartupError(RuntimeError):
    """The configuration is unsafe or incomplete; the app must not start."""


class PasswordRejected(ValueError):
    """A new password breaks the policy. The message never contains it."""


# ── Hashing ───────────────────────────────────────────
# Each check takes 64 MB; without a limit, parallel sign-ins could use up the memory.
# So two at a time, and the others wait.
_hash_slots = threading.BoundedSemaphore(2)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _hash_slots:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32
        )


def hash_password(password: str) -> str:
    with _hash_slots:
        return HASHER.hash(password)


def _is_old(stored: str) -> bool:
    return stored.startswith("scrypt$")


def _verify_scrypt(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, bytes.fromhex(digest))


def verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    try:
        if _is_old(stored):
            return _verify_scrypt(password, stored)
        with _hash_slots:
            return HASHER.verify(stored, password)
    except (Argon2Error, InvalidHashError, ValueError):
        return False


def _renew_hash(db: Session, row: AuthCredential | Account, password: str) -> None:
    """After a right password: store it with today's algorithm and cost, if it is not
    yet. Sessions go on, and a password that was changed meanwhile stays."""
    old = row.password_hash
    if not _is_old(old) and not HASHER.check_needs_rehash(old):
        return
    model = type(row)
    try:
        db.query(model).filter(model.password_hash == old).update(
            {"password_hash": hash_password(password)}, synchronize_session=False)
        db.commit()
    except SQLAlchemyError:  # signing in matters more; the next time will do
        logger.exception("a password hash could not be renewed")
        db.rollback()


# ── Credentials ───────────────────────────────────────
def check_password_policy(db: Session, password: str, *names: str) -> None:
    """Every place that sets a password asks this. ``names``: whose password it is."""
    if len(password.strip()) < MIN_PASSWORD_LENGTH:
        raise PasswordRejected(f"must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordRejected(f"must be at most {MAX_PASSWORD_LENGTH} characters")
    lowered = password.lower()
    for fragment in _BANNED_FRAGMENTS:
        if fragment in lowered:
            raise PasswordRejected(f'must not contain "{fragment}"')
    # Whoever guesses knows where these people work and what they are called.
    program = crud_settings.get_value(db, "program_name") or ""
    problem = password_rules.problem(password, (program, *names))
    if problem:
        raise PasswordRejected(problem)


def _get_credential(db: Session, role: str) -> AuthCredential | None:
    return db.query(AuthCredential).filter(AuthCredential.role == role).first()


def _reject_if_shared(db: Session, role: str, password: str) -> None:
    """The password alone decides the role, so the two must differ."""
    for other in db.query(AuthCredential).filter(AuthCredential.role != role):
        if verify_password(password, other.password_hash):
            raise PasswordRejected("must differ from the other role's password")


def _password_problems(db: Session, supplied: dict[str, str]) -> list[str]:
    """Why these passwords (role -> password) cannot be stored. Never echoes one."""
    problems = []
    words = crud_settings.trainee_words(db)
    for role, password in supplied.items():
        label = f"The {words['one'] if role == FELLOW else role} password"
        if not password:
            problems.append(f"{label} is missing")
            continue
        try:
            check_password_policy(db, password)
            _reject_if_shared(db, role, password)
        except PasswordRejected as error:
            problems.append(f"{label} {error}")
    if len(supplied) == len(ROLES) and supplied[CHIEF] and supplied[CHIEF] == supplied[FELLOW]:
        problems.append(f"The chief and {words['one']} passwords must be different")
    return problems


def _first_version() -> int:
    """Where a new credential's session versions start: above any used before.

    The signing key can outlive the database (SECRET_KEY, or a kept key file).
    Counting from 1 again would let in whoever was signed in to the old one.
    """
    return int(time.time())


def _store_new(db: Session, supplied: dict[str, str]) -> None:
    for role, password in supplied.items():
        db.add(AuthCredential(
            role=role, password_hash=hash_password(password), token_version=_first_version()))
    db.commit()


def seed_credentials(db: Session, chief_password: str, fellow_password: str) -> None:
    """Store passwords given in the environment. Optional: without them the
    first visitor chooses them in the browser. Never stops the start."""
    supplied = {CHIEF: chief_password, FELLOW: fellow_password}
    missing = [role for role in ROLES if _get_credential(db, role) is None]
    # Browser setup is for installs without any password; see needs_setup.
    advice = "Open the app in a browser to choose passwords."
    if len(missing) == 1:
        advice = f"Set the {missing[0]} password with 'python -m manage set-password {missing[0]}'."
    if not any(supplied.values()):
        if missing:
            logger.warning("No %s password yet. %s", " or ".join(missing), advice)
        return
    if not missing:
        logger.warning(
            "CHIEF_PASSWORD/FELLOW_PASSWORD are ignored: passwords were already set. "
            "Change them in Settings or with 'python -m manage set-password'."
        )
        return
    wanted = {role: supplied[role] for role in missing}
    problems = _password_problems(db, wanted)
    if problems:
        logger.warning(
            "CHIEF_PASSWORD/FELLOW_PASSWORD were not used: %s. %s", "; ".join(problems), advice
        )
        return
    _store_new(db, wanted)


# ── First-run setup ───────────────────────────────────
# A new install has no passwords, and whoever opens it first chooses them. That
# is only offered for a while after the app starts, so an install that is left
# unfinished does not stay open to claim.
SETUP_MINUTES = 60
_started_at = time.monotonic()
_setup_lock = threading.Lock()


class AlreadySetUp(Exception):
    pass


def needs_setup(db: Session) -> bool:
    return db.query(AuthCredential).first() is None


def setup_window_open() -> bool:
    return time.monotonic() - _started_at < SETUP_MINUTES * 60


def create_first_passwords(db: Session, chief_password: str, fellow_password: str) -> None:
    supplied = {CHIEF: chief_password, FELLOW: fellow_password}
    with _setup_lock:  # two people finishing setup at once: only one wins
        if not needs_setup(db):
            raise AlreadySetUp
        problems = _password_problems(db, supplied)
        if problems:
            raise PasswordRejected(". ".join(problems))
        _store_new(db, supplied)


def set_password(db: Session, role: str, password: str) -> None:
    """Replace a role's password and end all of its sessions."""
    from services.audit import record_change

    if role not in ROLES:
        raise PasswordRejected(f"role must be one of {', '.join(ROLES)}")
    check_password_policy(db, password)
    _reject_if_shared(db, role, password)

    credential = _get_credential(db, role)
    if credential is None:
        credential = AuthCredential(role=role, password_hash="", token_version=_first_version())
        db.add(credential)
    credential.password_hash = hash_password(password)
    credential.token_version = credential.token_version + 1
    credential.updated_at = datetime.utcnow()
    db.commit()
    record_change(db, "auth", "password_change", entity_id=role)


def shared_login_on(db: Session, role: str) -> bool:
    """The chief can switch the shared trainee login off, never the chief's."""
    from crud import settings as crud_settings

    return role == CHIEF or crud_settings.get_value(db, "shared_fellow_login")


def end_shared_sessions(db: Session, role: str) -> None:
    """Not committed."""
    credential = _get_credential(db, role)
    if credential is not None:
        credential.token_version += 1


class SignIn(NamedTuple):
    """Whom a right password lets in. ``version`` was read together with the hash it
    was checked against. A session must carry this one: if the password is changed
    before the session is made, a newer version would let the old password in."""
    role: str
    version: int
    account: Account | None = None


def authenticate(db: Session, password: str) -> SignIn | None:
    """Return what this shared password opens, or ``None``.

    Both hashes are always computed so timing does not reveal which matched.
    """
    stored = {row.role: row for row in db.query(AuthCredential)}
    versions = {role: row.token_version for role, row in stored.items()}
    matched = [role for role in ROLES
               if role in stored and verify_password(password, stored[role].password_hash)]
    if not matched or not shared_login_on(db, matched[0]):
        return None
    _renew_hash(db, stored[matched[0]], password)
    return SignIn(matched[0], versions[matched[0]])


# ── Own logins ────────────────────────────────────────
def login_key(name: str) -> str:
    """How a typed name is compared: any case, spacing and accents."""
    plain = unicodedata.normalize("NFKD", name)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split()).casefold()


def can_sign_in(account: Account) -> bool:
    return bool(account.active and account.password_hash and account.person.active)


def account_named(db: Session, name: str) -> Account | None:
    key = login_key(name)
    found = [row for row in db.query(Account) if login_key(row.person.name) == key]
    return found[0] if len(found) == 1 else None


def authenticate_person(db: Session, name: str, password: str) -> SignIn | None:
    account = account_named(db, name)
    stored = account.password_hash if account is not None and can_sign_in(account) else ""
    found = SignIn(account.role, account.token_version, account) if stored else None
    # The same work for every name, or the time would reveal who has a login: one
    # Argon2id hash, and one of scrypt as long as anybody still has an old one.
    if not stored or _is_old(stored):
        hash_password(password)
    if not _is_old(stored) and db.query(Account.id).filter(
            Account.password_hash.startswith("scrypt$")).first():
        _scrypt(password, bytes(16), *SCRYPT_COST)
    if not verify_password(password, stored):
        return None
    _renew_hash(db, account, password)
    return found


def check_own_password(db: Session, account: Account, password: str) -> None:
    """Rules for a password somebody chooses for their own login."""
    check_password_policy(db, password, account.person.name)
    name = login_key(account.person.name)
    if len(name) >= 5 and name in login_key(password):
        raise PasswordRejected("must not contain your name")
    # Others know the shared passwords. A trainee's guess at the chief's one is
    # not confirmed here.
    for role in ROLES if account.role == CHIEF else (FELLOW,):
        credential = _get_credential(db, role)
        if credential and verify_password(password, credential.password_hash):
            raise PasswordRejected("must differ from the shared passwords")


# ── Signing key ───────────────────────────────────────
_secret_key: str | None = None


def load_secret_key(supplied: str, data_dir: str) -> str:
    """Return the supplied key, else the one stored in (or created under) data_dir."""
    if supplied:
        if len(supplied) < _MIN_SECRET_LENGTH:
            raise StartupError(
                f"Refusing to start: SECRET_KEY must be at least {_MIN_SECRET_LENGTH} characters."
            )
        return supplied

    path = os.path.join(data_dir, "secret_key")
    if not os.path.exists(path):
        # Written privately (mkstemp is 0600) and linked into place, so another
        # process can neither read a partial key nor have its own overwritten.
        fd, temporary = tempfile.mkstemp(dir=data_dir, prefix=".secret_key-")
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(secrets.token_urlsafe(48))
            os.link(temporary, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(temporary)

    if os.stat(path).st_mode & 0o077:
        os.chmod(path, 0o600)
    with open(path) as handle:
        key = handle.read().strip()
    if len(key) < _MIN_SECRET_LENGTH:
        raise StartupError(f"Refusing to start: {path} is damaged. Delete it to generate a new key.")
    return key


def get_secret_key() -> str:
    global _secret_key
    if _secret_key is None:
        _secret_key = load_secret_key(settings.SECRET_KEY, str(storage.data_dir()))
    return _secret_key


# ── Session tokens ────────────────────────────────────
def issue_token(db: Session, role: str, account: Account | None = None,
                version: int | None = None) -> str:
    """``version``: from :class:`SignIn`, after a password check. Else today's."""
    if version is None:
        version = (account or _get_credential(db, role)).token_version
    now = int(time.time())
    claims = {
        "role": role,
        "ver": version,
        "iat": now,
        "exp": now + SESSION_SECONDS[role],
    }
    if account is not None:
        claims["acc"] = account.id
    return jwt.encode(claims, get_secret_key(), algorithm="HS256")


def caller_of(account: Account) -> Caller:
    return Caller(account.role, account.fellow_id, account.person.name, account.id)


def session_caller(db: Session, token: str | None) -> Caller | None:
    """Who holds this valid, unrevoked session token, else ``None``. A demo named
    in the token counts for chiefs only."""
    if not token:
        return None
    try:
        claims = jwt.decode(
            token,
            get_secret_key(),
            algorithms=["HS256"],
            options={"require": ["role", "ver", "iat", "exp"]},
        )
    except jwt.PyJWTError:
        return None
    role = claims["role"]
    if role not in ROLES:
        return None
    demo = str(claims["demo"]) if role == CHIEF and claims.get("demo") else None
    if "acc" in claims:
        account = db.get(Account, claims["acc"])
        if (account is None or not can_sign_in(account) or account.role != role
                or account.token_version != claims["ver"]):
            return None
        return replace(caller_of(account), demo=demo)
    credential = _get_credential(db, role)
    if (credential is None or credential.token_version != claims["ver"]
            or not shared_login_on(db, role)):
        return None
    return Caller(role, demo=demo)


def wants_secure_cookie(scheme: str, headers: Headers) -> bool:
    """HTTPS-only cookies when the visitor uses HTTPS, so plain-HTTP installs work.

    Not every HTTPS proxy sends X-Forwarded-Proto. Browsers name the address
    they are on in Origin with every sign-in, so that counts too. Both headers
    are only ever used to add protection: a client that forges one restricts
    its own cookie and nothing else.
    """
    if settings.COOKIE_SECURE is not None:
        return settings.COOKIE_SECURE
    forwarded = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    origin = headers.get("origin", "").lower()
    return scheme == "https" or forwarded == "https" or origin.startswith("https://")


def _secure_for(request: Request) -> bool:
    return wants_secure_cookie(request.url.scheme, request.headers)


def set_session_cookie(response: Response, db: Session, role: str, request: Request,
                       account: Account | None = None, version: int | None = None) -> None:
    _set_cookie(response, request, issue_token(db, role, account, version), SESSION_SECONDS[role])


def _set_cookie(response: Response, request: Request, token: str, seconds: int) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=seconds,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_secure_for(request),
    )


def set_session_demo(response: Response, request: Request, demo: str | None) -> None:
    """The same session, ending at the same time, now in ``demo`` or in none. For
    a request whose session the access policy has checked."""
    claims = jwt.decode(request.cookies[SESSION_COOKIE], get_secret_key(), algorithms=["HS256"])
    claims.pop("demo", None)
    if demo:
        claims["demo"] = demo
    _set_cookie(response, request, jwt.encode(claims, get_secret_key(), algorithm="HS256"),
                max(1, claims["exp"] - int(time.time())))


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        SESSION_COOKIE, path="/", httponly=True, samesite="strict", secure=_secure_for(request)
    )


# ── Login throttling ──────────────────────────────────
class RateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Too many failed attempts")
        self.retry_after = retry_after


def client_key(host: str | None) -> str:
    """Throttling identity of a peer address: IPv4 address or IPv6 /64."""
    if not host:
        return "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class LoginRateLimiter:
    """In-process count of failed password checks (run a single worker).

    ``reserve`` books the attempt as a failure *before* the slow hash check and
    ``release`` takes it back on success, so parallel guesses cannot slip past
    the limit.

    The global cap is counted apart for addresses that signed in successfully
    before. Otherwise anyone could keep everybody out of the app for good by
    sending 100 wrong passwords every ten minutes. At most ``GLOBAL_LIMIT``
    entries are held for each of the two groups.
    """

    CLIENT_LIMIT, CLIENT_WINDOW = 10, 5 * 60
    GLOBAL_LIMIT, GLOBAL_WINDOW = 100, 10 * 60
    MAX_KNOWN = 1000

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: deque[tuple[float, str]] = deque()
        self._known: dict[str, None] = {}  # insertion-ordered, oldest first

    def reserve(self, client: str) -> tuple[float, str]:
        with self._lock:
            now = self._clock()
            while self._failures and now - self._failures[0][0] >= self.GLOBAL_WINDOW:
                self._failures.popleft()
            recent = [
                at for at, who in self._failures if who == client and now - at < self.CLIENT_WINDOW
            ]
            if len(recent) >= self.CLIENT_LIMIT:
                raise RateLimited(int(recent[0] + self.CLIENT_WINDOW - now) + 1)
            known = client in self._known
            group = [at for at, who in self._failures if (who in self._known) == known]
            if len(group) >= self.GLOBAL_LIMIT:
                raise RateLimited(int(group[0] + self.GLOBAL_WINDOW - now) + 1)
            entry = (now, client)
            self._failures.append(entry)
            return entry

    def release(self, entry: tuple[float, str]) -> None:
        """The password was right: forget the attempt, remember the address."""
        with self._lock:
            self._known.pop(entry[1], None)
            self._known[entry[1]] = None
            if len(self._known) > self.MAX_KNOWN:
                del self._known[next(iter(self._known))]
            try:
                self._failures.remove(entry)
            except ValueError:
                pass

    def knows(self, client: str) -> bool:
        with self._lock:
            return client in self._known

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._known.clear()


login_limiter = LoginRateLimiter()
