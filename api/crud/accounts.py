"""People's own logins: one-time codes, passwords, switching off.

The app sends no email. The chief creates a login, gets a code to hand over, and
the person exchanges it for a password of their own. A code is shown once and
stored as a hash, works once, and expires. Whatever takes access away raises
``token_version``, which ends every open session of that login at once.
"""

import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from crud.conferences import Refused
from models import Account, Fellow
from services import auth_service
from services.audit import record_change, record_changes

INVITE_DAYS = 7
# 16 of these are 80 bits. No I, L, O or U: a code may be read out or copied by hand.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_INVALID = "This code does not work. It may have expired or been used already. Ask your chief for a new one"


# ── Codes ─────────────────────────────────────────────
def _new_code() -> str:
    letters = "".join(secrets.choice(_ALPHABET) for _ in range(16))
    return "-".join(letters[n:n + 4] for n in range(0, 16, 4))


def _hash_code(code: str) -> str:
    plain = re.sub(r"[^0-9A-Z]", "", code.upper()).translate(str.maketrans("OIL", "011"))
    return hashlib.sha256(plain.encode()).hexdigest()


def _invite(account: Account) -> str:
    code = _new_code()
    account.invite_hash = _hash_code(code)
    account.invite_expires_at = datetime.utcnow() + timedelta(days=INVITE_DAYS)
    return code


def _drop_invite(account: Account) -> None:
    account.invite_hash = account.invite_expires_at = None


# ── Reading ───────────────────────────────────────────
def status(account: Account) -> str:
    if not account.active:
        return "off"
    if account.password_hash:
        return "ready"
    waiting = account.invite_hash and account.invite_expires_at > datetime.utcnow()
    return "invited" if waiting else "needs_code"


def _facts(account: Account) -> dict:
    """What the change log keeps: never a code, a password or a hash."""
    return {"id": account.id, "fellow_id": account.fellow_id, "name": account.person.name,
            "role": account.role, "status": status(account)}


def list_accounts(db: Session) -> list[Account]:
    return sorted(db.query(Account), key=lambda row: row.person.name.casefold())


def get_account(db: Session, account_id: str) -> Account:
    row = db.get(Account, account_id)
    if row is None:
        raise Refused(404, "Login not found")
    return row


def names_in_use(db: Session) -> dict[str, Fellow]:
    """Who signs in with which name."""
    return {auth_service.login_key(row.person.name): row.person for row in db.query(Account)}


def refuse_same_name(used: dict[str, Fellow], name: str, own_id: str) -> None:
    """People sign in with their name, so two logins must not share one."""
    other = used.get(auth_service.login_key(name))
    if other is not None and other.id != own_id:
        raise Refused(409, f"{other.name} already signs in with this name. "
                           "Change one of the two names first")


# ── The chief's side ──────────────────────────────────
def create(db: Session, person_ids: list[str], role: str) -> list[tuple[Account, str]]:
    """Logins with their codes. All of them or none."""
    made, used = [], names_in_use(db)
    for person_id in dict.fromkeys(person_ids):
        person = db.get(Fellow, person_id)
        if person is None:
            raise Refused(404, "Person not found")
        if not person.active:
            raise Refused(422, f"{person.name} is inactive")
        if db.query(Account.id).filter(Account.fellow_id == person_id).first():
            raise Refused(409, f"{person.name} already has a login")
        refuse_same_name(used, person.name, person_id)
        used[auth_service.login_key(person.name)] = person
        # Starts above any version used before, see auth_service._first_version.
        account = Account(person=person, role=role, active=True, token_version=int(time.time()))
        code = _invite(account)
        db.add(account)
        db.flush()
        made.append((account, code))
    db.commit()
    # One commit for all entries: one each held up everybody else for seconds.
    record_changes(db, "account", "create",
                   [(account.id, None, _facts(account)) for account, _ in made])
    return made


def reset(db: Session, account: Account) -> str:
    """A new code. The old password and all sessions stop working now, not later."""
    if not account.active:
        raise Refused(409, "This login is off. Turn it on first")
    before = _facts(account)
    account.password_hash = None
    account.token_version += 1
    code = _invite(account)
    db.commit()
    record_change(db, "account", "reset", before=before, after=_facts(account))
    return code


def _switch_off(account: Account) -> None:
    account.active = False
    account.token_version += 1
    _drop_invite(account)


def update(db: Session, account: Account, *, role: str | None = None,
           active: bool | None = None) -> Account:
    before = _facts(account)
    if role is not None and role != account.role:
        account.role = role
        account.token_version += 1
    if active is False and account.active:
        _switch_off(account)
    elif active and not account.active:
        if not account.person.active:
            raise Refused(409, f"{account.person.name} is inactive. Make this person active first")
        account.active = True
    db.commit()
    if _facts(account) != before:
        record_change(db, "account", "update", before=before, after=_facts(account))
    return account


def remove(db: Session, account: Account) -> None:
    """The login goes, the person stays."""
    before = _facts(account)
    db.delete(account)
    db.commit()
    record_change(db, "account", "delete", entity_id=before["id"], before=before)


def end_access(db: Session, person: Fellow) -> tuple[Account, dict] | None:
    """Somebody became inactive. Not committed; returns what ``log_end`` needs."""
    account = db.query(Account).filter(Account.fellow_id == person.id).first()
    if account is None or not account.active:
        return None
    before = _facts(account)
    _switch_off(account)
    return account, before


def log_end(db: Session, ended: tuple[Account, dict] | None) -> None:
    if ended:
        record_change(db, "account", "update", before=ended[1], after=_facts(ended[0]))


# ── The person's side ─────────────────────────────────
def find_invite(db: Session, code: str) -> Account:
    account = db.query(Account).filter(Account.invite_hash == _hash_code(code)).first()
    if account is None or not account.person.active or status(account) != "invited":
        raise Refused(404, _INVALID)
    return account


def accept(db: Session, code: str, password: str) -> Account:
    """Exchange the code for a password. ``PasswordRejected`` leaves the code usable."""
    account = find_invite(db, code)
    auth_service.check_own_password(db, account, password)
    # In one statement: of two people sending the same code, one gets nothing.
    used = db.query(Account).filter(
        Account.id == account.id, Account.active.is_(True),
        Account.invite_hash == _hash_code(code),
    ).update({
        "password_hash": auth_service.hash_password(password), "invite_hash": None,
        "invite_expires_at": None, "token_version": Account.token_version + 1,
    }, synchronize_session=False)
    db.commit()
    if not used:
        raise Refused(404, _INVALID)
    db.refresh(account)
    record_change(db, "account", "accept", after=_facts(account),
                  actor=auth_service.caller_of(account))
    return account


def change_password(db: Session, account: Account, password: str) -> None:
    """Ends all sessions of this login; the caller gets a new one."""
    auth_service.check_own_password(db, account, password)
    # Hashing takes a moment. A reset by the chief in between must win.
    done = db.query(Account).filter(
        Account.id == account.id, Account.token_version == account.token_version,
    ).update({"password_hash": auth_service.hash_password(password),
              "token_version": Account.token_version + 1}, synchronize_session=False)
    db.commit()
    if not done:
        raise Refused(409, "Your login was changed a moment ago. Sign in again")
    db.refresh(account)
    record_change(db, "account", "password_change", after=_facts(account))
