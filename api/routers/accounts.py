"""People's own logins, for the chief (prefix /api/accounts).

What the person does with the code is in ``routers/auth.py``.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import accounts as crud_accounts
from database import get_db
from models import Account
from schemas import (
    AccountCreateRequest,
    AccountInviteListResponse,
    AccountInviteResponse,
    AccountListResponse,
    AccountResponse,
    AccountUpdateRequest,
)

router = APIRouter()


def _response(account: Account) -> AccountResponse:
    state = crud_accounts.status(account)
    return AccountResponse(
        id=account.id, fellow_id=account.fellow_id, name=account.person.name, role=account.role,
        status=state, created_at=account.created_at,
        code_expires_at=account.invite_expires_at if state == "invited" else None)


def _invited(account: Account, code: str) -> AccountInviteResponse:
    return AccountInviteResponse(account=_response(account), code=code)


@router.get("", response_model=AccountListResponse)
def list_accounts(db: Session = Depends(get_db)):
    return AccountListResponse(accounts=[_response(row) for row in crud_accounts.list_accounts(db)])


@router.post("", response_model=AccountInviteListResponse, status_code=201)
def create_accounts(body: AccountCreateRequest, db: Session = Depends(get_db)):
    """Logins for one or many people. The codes are in this answer and nowhere else."""
    made = crud_accounts.create(db, body.fellow_ids, body.role)
    return AccountInviteListResponse(invites=[_invited(account, code) for account, code in made])


@router.post("/{account_id}/reset", response_model=AccountInviteResponse)
def reset_account(account_id: str, db: Session = Depends(get_db)):
    """A new code, for a forgotten password or an expired code."""
    account = crud_accounts.get_account(db, account_id)
    return _invited(account, crud_accounts.reset(db, account))


@router.put("/{account_id}", response_model=AccountResponse)
def update_account(account_id: str, body: AccountUpdateRequest, db: Session = Depends(get_db)):
    if body.role is None and body.active is None:
        raise HTTPException(status_code=400, detail="No fields to update")
    account = crud_accounts.get_account(db, account_id)
    return _response(crud_accounts.update(db, account, role=body.role, active=body.active))


@router.delete("/{account_id}")
def delete_account(account_id: str, db: Session = Depends(get_db)):
    crud_accounts.remove(db, crud_accounts.get_account(db, account_id))
    return {"message": "Login removed"}
