"""Who is calling: a role, and the person when they signed in with their own login.

The two shared logins have no person. A trainee on the shared login may act for
any trainee, as always; one with an own login only for themselves. Routes that
trainees can reach and that belong to somebody call ``require_own``.
"""

from dataclasses import dataclass

from fastapi import HTTPException, Request

CHIEF = "chief"
FELLOW = "fellow"  # a trainee, whatever the program calls them


@dataclass(frozen=True)
class Caller:
    role: str | None = None  # None: not signed in
    person_id: str | None = None  # None: a shared login
    name: str | None = None
    account_id: str | None = None
    demo: str | None = None  # the demo this session is in; chiefs only

    @property
    def only_for_self(self) -> bool:
        return self.role != CHIEF and self.person_id is not None


def request_caller(request: Request) -> Caller:
    """The caller, as established by the access policy."""
    return getattr(request.state, "caller", None) or Caller()


def require_own(request: Request, person_id: str) -> None:
    """403 when a trainee with an own login acts for somebody else."""
    caller = request_caller(request)
    if caller.only_for_self and caller.person_id != person_id:
        raise HTTPException(status_code=403, detail="You can only do this for yourself")
