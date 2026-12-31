import html
import re
from datetime import date, datetime, time
from typing import Annotated, Any, Literal, Optional
from urllib.parse import unquote_plus, urlsplit

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from services.ai_client import MODEL_NAME
from services.ai_providers import PROVIDERS
from services.auth_service import MAX_PASSWORD_LENGTH
from services.call_logic import check_call_date
from services.phi_guard import IDENTIFIERS, IdentifierText, StrictText, check_text
from services.specialty_sets import DEFAULT_SET, known_set
from services.upload_limits import FILE_CEILING_MB, TOTAL_CEILING_MB
from services.uploads import STORED_NAME
from version import VERSION

_Date = date

# Shown beside scheduling warnings: a fairness aid, never a compliance verdict.
SCHEDULING_NOTE = "Scheduling checks only — not an ACGME compliance determination."

# Far beyond any real list, and still a number the database can hold.
MAX_OFFSET = 1_000_000

# ── Shared enums (kept in sync with DB check constraints) ──
FELLOW_ROLES = ["fellow", "resident", "attending", "other"]
PROJECT_TYPES = ["qi", "case_report", "retrospective_study", "prospective_study", "other"]
PROJECT_STAGES = [
    "idea",
    "approvals",
    "data_collection",
    "analysis",
    "writing",
    "submitted",
    "complete",
]
ARTICLE_STATUSES = ["proposed", "assigned", "presented", "in_pool"]
TASK_STATUSES = ["todo", "doing", "done"]
IRB_STATUSES = [
    "not_required",
    "not_submitted",
    "pending",
    "approved",
    "exempt",
    "expired",
]


def _one_of(field: str, allowed: list[str]) -> Any:
    """Return a pydantic field validator that restricts values to ``allowed``.

    ``None`` is always permitted so request models can express "leave
    unchanged" via a missing/empty field.
    """

    @field_validator(field)
    @classmethod
    def _check(cls, v):
        if v is not None and v not in allowed:
            raise ValueError(f"{field} must be one of {allowed}")
        return v

    return _check


# ── URLs ──────────────────────────────────────────────
def _check_url_text(url: str) -> None:
    """The patient-information rules on what a link says once it is decoded.

    Links nest: a redirect or sign-in link carries another one, encoded again.
    """
    text = url
    for _ in range(6):
        decoded = html.unescape(unquote_plus(text))
        if decoded == text:
            break
        text = decoded
    else:
        raise ValueError("is encoded too many times. Use the plain link")
    check_text(text, IDENTIFIERS)
    # As words: /mrn/00/48/29, {"mrn": "..."}, ?patientMrn=...
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    check_text(re.sub(r"[^\w.-]+", " ", words), IDENTIFIERS)


def _check_http_url(value: str) -> str:
    """Only absolute http(s) links; ``javascript:`` and friends never get stored."""
    value = value.strip()
    if len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        raise ValueError("must be a valid http or https URL")
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("must be a valid http or https URL")
    _check_url_text(value)
    return value


def _check_https_url(value: str) -> str:
    """Conference material: an encrypted link, and none that carries a sign-in."""
    value = _check_http_url(value)
    parts = urlsplit(value)
    if parts.scheme != "https" or "@" in parts.netloc:
        raise ValueError("must be a valid https URL")
    return value


def _check_document_url(value: str) -> str:
    """An http(s) link, or the path of a PDF uploaded to this app."""
    prefix = "/api/files/"
    if value.startswith(prefix) and STORED_NAME.fullmatch(value[len(prefix):]):
        return value
    return _check_http_url(value)


# Use HttpUrlStr for every user-supplied link.
HttpUrlStr = Annotated[str, AfterValidator(_check_http_url)]
HttpsUrlStr = Annotated[str, AfterValidator(_check_https_url)]
DocumentUrlStr = Annotated[str, AfterValidator(_check_document_url)]


# ── Text and dates in requests ────────────────────────
def _check_hex_color(value: str) -> str:
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise ValueError("color must be a hex color like #FF5722")
    return value


def _check_doi(value: str) -> str:
    """The bare DOI: an open text field next to it would invite notes."""
    value = re.sub(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip())
    if not re.fullmatch(r"10\.\d+(?:\.\d+)*/[!-~]+", value):
        raise ValueError("must be a DOI like 10.1000/clinical.2024.001")
    return value


HexColor = Annotated[str, AfterValidator(_check_hex_color)]
DoiStr = Annotated[IdentifierText, Field(max_length=300), AfterValidator(_check_doi)]
ArticleTitle = Annotated[IdentifierText, Field(max_length=1000)]
ShortText = Annotated[StrictText, Field(max_length=300)]
PersonName = Annotated[StrictText, Field(max_length=255)]
LabelName = Annotated[StrictText, Field(max_length=100)]
StarterSetName = Annotated[str, Field(max_length=100), AfterValidator(known_set)]
# Any date a person enters. A birth year does not fit.
CallDate = Annotated[_Date, AfterValidator(check_call_date)]


# ── Auth ──────────────────────────────────────────────
class LoginRequest(BaseModel):
    """With a name it is somebody's own login; without, a shared one."""

    name: Optional[PersonName] = None
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class AuthMethodsResponse(BaseModel):
    own_logins: bool  # at least one person has a login of their own
    shared_fellow_login: bool
    trainee_word: str = "fellow"  # what the program calls its trainees


class InviteCheckRequest(BaseModel):
    code: str = Field(max_length=64)


class InviteCheckResponse(BaseModel):
    name: str  # what the person will sign in with
    program_name: str
    expires_at: datetime


class InviteAcceptRequest(BaseModel):
    code: str = Field(max_length=64)
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class OwnPasswordRequest(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class SetupRequest(BaseModel):
    chief_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    fellow_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    time_zone: str = Field(max_length=64)
    # Optional: which starter label set to add on this install.
    starter_set: StarterSetName = DEFAULT_SET
    # Optional: what the program calls its trainees.
    trainee_word: Literal["fellow", "resident", "trainee"] = "fellow"


class SetupStatusResponse(BaseModel):
    needed: bool
    open: bool


class SessionResponse(BaseModel):
    role: str
    program_name: str
    fellow_options: list[str]
    time_zone: str  # decides what "today" is, see services/clock.py
    academic_year_start_month: int = 7  # decides the year the app counts by
    trainee_word: str = "fellow"  # what the program calls its trainees
    # Who it is, when signed in with an own login. Null behind a shared one.
    person_id: Optional[str] = None
    person_name: Optional[str] = None
    demo: bool = False  # this session is in Demo Mode
    demo_available: bool = False  # whether to offer it: a chief, and not switched off
    version: str = VERSION  # of the app; only people who signed in are told


class PasswordChangeRequest(BaseModel):
    role: Literal["chief", "fellow"]
    current_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class BackupDownloadRequest(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class BackupTicketResponse(BaseModel):
    url: str  # works once, for the login that asked, within a minute


class BackupStatusResponse(BaseModel):
    last_downloaded_at: Optional[datetime] = None  # one that was sent completely
    size_bytes: Optional[int] = None  # before compression; null when none is possible
    unavailable: Optional[str] = None  # why none is possible
    downloading: bool


class LogoutResponse(BaseModel):
    message: str


# ── Own logins ────────────────────────────────────────
LoginRole = Literal["chief", "fellow"]


class AccountResponse(BaseModel):
    id: str
    fellow_id: str
    name: str
    role: str
    status: str  # ready, invited, needs_code or off
    code_expires_at: Optional[datetime] = None
    created_at: datetime


class AccountListResponse(BaseModel):
    accounts: list[AccountResponse]


class AccountInviteResponse(BaseModel):
    """The only time the code is shown."""

    account: AccountResponse
    code: str


class AccountInviteListResponse(BaseModel):
    invites: list[AccountInviteResponse]


class AccountCreateRequest(BaseModel):
    fellow_ids: list[str] = Field(min_length=1, max_length=200)
    role: LoginRole = "fellow"


class AccountUpdateRequest(BaseModel):
    role: Optional[LoginRole] = None
    active: Optional[bool] = None


# ── Labels ────────────────────────────────────────────
class LabelResponse(BaseModel):
    id: str
    name: str
    label_type: str
    color: Optional[str] = None
    article_count: int = 0

    model_config = {"from_attributes": True}


class LabelCreateRequest(BaseModel):
    name: LabelName
    color: Optional[HexColor] = None


class LabelUpdateRequest(BaseModel):
    name: Optional[LabelName] = None
    color: Optional[HexColor] = None


class LabelListResponse(BaseModel):
    labels: list[LabelResponse]


class LabelSuggestion(BaseModel):
    id: str
    name: str
    color: Optional[str] = None


class StarterSetRequest(BaseModel):
    """Apply a starter label set; adds missing labels, never removes any."""

    set_name: StarterSetName


class StarterSetResponse(BaseModel):
    added: list[str]
    skipped: list[str]


class StarterSetGroup(BaseModel):
    heading: str
    specialties: list[str]


class StarterSetListResponse(BaseModel):
    """The names to choose from. Besides these there is ``none``."""

    default: str
    groups: list[StarterSetGroup]


class LabelBulkDeleteRequest(BaseModel):
    label_ids: list[Annotated[str, Field(max_length=36)]] = Field(min_length=1, max_length=200)


class LabelBulkDeleteResponse(BaseModel):
    deleted: int
    missing: int  # already gone when the request came in


# ── Articles ──────────────────────────────────────────
class ArticleResponse(BaseModel):
    id: str
    title: str
    abstract: str
    doi: Optional[str] = None
    pdf_url: Optional[str] = None
    is_recommended: bool
    is_required: bool
    status: str
    created_at: datetime
    updated_at: datetime
    presentation_count: int = 0
    labels: list[LabelResponse] = []

    model_config = {"from_attributes": True}


class ArticleListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    articles: list[ArticleResponse]


class ArticleDetailResponse(BaseModel):
    id: str
    title: str
    abstract: str
    doi: Optional[str] = None
    pdf_url: Optional[str] = None
    is_recommended: bool
    is_required: bool
    status: str
    created_at: datetime
    updated_at: datetime
    presentations: list["PresentationResponse"]
    similar_articles: list["SimilarArticleResponse"]
    labels: list[LabelResponse] = []

    model_config = {"from_attributes": True}


class ArticleUpdateRequest(BaseModel):
    title: Optional[ArticleTitle] = None
    abstract: Optional[IdentifierText] = None
    doi: Optional[DoiStr] = None
    pdf_url: Optional[DocumentUrlStr] = None
    status: Optional[str] = None
    is_recommended: Optional[bool] = None
    is_required: Optional[bool] = None
    label_ids: Optional[list[str]] = Field(default=None, max_length=100)
    label_names: Optional[list[LabelName]] = Field(default=None, max_length=100)

    _check_status = _one_of("status", ARTICLE_STATUSES)


class ArticleUpdateResponse(BaseModel):
    id: str
    message: str
    embeddings_regenerated: bool


class ArticleDeleteResponse(BaseModel):
    message: str
    deleted_presentation_count: int


class UploadPreviewResponse(BaseModel):
    title: str
    abstract: str
    doi: Optional[str] = None
    pdf_url: Optional[str] = None
    status: str
    extracted_at: datetime
    needs_review: bool


class DOIResolutionResponse(BaseModel):
    title: str
    abstract: str
    doi: str
    journal: Optional[str] = None
    authors: list[str] = []
    published_date: Optional[str] = None


class DedupMatch(BaseModel):
    id: str
    title: str
    similarity: float
    prior_presentations: list["PresentationBrief"]


class DedupCheckResponse(BaseModel):
    matches: list[DedupMatch]
    warning: Optional[str] = None


# ── Presentations / Schedule ──────────────────────────
class PresentationBrief(BaseModel):
    fellow_name: str
    date: date


class PresentationResponse(BaseModel):
    id: str
    article_id: Optional[str] = None
    article_title: Optional[str] = None
    fellow_name: str
    date: date
    assigned_at: datetime
    swapped_at: Optional[datetime] = None
    series_name: Optional[str] = None

    model_config = {"from_attributes": True}


class PresentationCreateRequest(BaseModel):
    # The date is often fixed months before the article is chosen.
    article_id: Optional[str] = None
    fellow_name: PersonName
    date: CallDate


class PresentationCreateResponse(BaseModel):
    id: str
    message: str
    article_id: Optional[str] = None
    fellow_name: str
    date: date


class PresentationUpdateRequest(BaseModel):
    article_id: Optional[str] = None
    fellow_name: Optional[PersonName] = None
    # The alias matters: ``date: Optional[date] = None`` would mean "only None".
    date: Optional[CallDate] = None


class PresentationUpdateResponse(BaseModel):
    id: str
    message: str
    swapped_at: datetime
    previous_fellow: str
    previous_date: date


class ScheduleResponse(BaseModel):
    year: int
    presentations: list[PresentationResponse]
    unassigned_dates: list[str]


class UpcomingScheduleResponse(BaseModel):
    upcoming: list[PresentationResponse]
    next_3_presentations: int


# ── Search ────────────────────────────────────────────
class SearchResultItem(BaseModel):
    article_id: str
    title: str
    abstract: str
    similarity: float
    doi: Optional[str] = None
    presentations: list[PresentationBrief]
    labels: list[LabelResponse] = []


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResultItem]
    total_results: int


class SimilarArticleResponse(BaseModel):
    id: str
    title: str
    similarity: float


# ── Fellows ───────────────────────────────────────────
class FellowResponse(BaseModel):
    id: str
    name: str
    role: str = "fellow"
    active: bool = True
    training_year: Optional[int] = None  # the level today
    finishing: bool = False  # past the program's last level: the chief has to decide
    created_at: datetime


class FellowListResponse(BaseModel):
    fellows: list[FellowResponse]


class FellowCreateRequest(BaseModel):
    name: PersonName
    role: str = "fellow"
    active: bool = True
    training_year: Optional[int] = Field(default=None, ge=1, le=10)

    _check_role = _one_of("role", FELLOW_ROLES)


class FellowBulkItem(BaseModel):
    name: PersonName
    role: str = "fellow"
    training_year: Optional[int] = Field(default=None, ge=1, le=10)

    _check_role = _one_of("role", FELLOW_ROLES)


class FellowBulkRequest(BaseModel):
    people: list[FellowBulkItem] = Field(min_length=1, max_length=200)


class FellowBulkResponse(BaseModel):
    created: list[FellowResponse]
    already_there: list[str]  # names left out, as they were sent


class FellowUpdateRequest(BaseModel):
    name: Optional[PersonName] = None
    role: Optional[str] = None
    active: Optional[bool] = None
    training_year: Optional[int] = Field(default=None, ge=1, le=10)

    _check_role = _one_of("role", FELLOW_ROLES)


# ── Projects ──────────────────────────────────────────
class ProjectContributorResponse(BaseModel):
    fellow_id: str
    name: str
    role: str = "fellow"


class TaskResponse(BaseModel):
    id: str
    title: str
    status: str
    due_date: Optional[date] = None
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TaskCreateRequest(BaseModel):
    title: ShortText
    status: Optional[str] = "todo"
    due_date: Optional[CallDate] = None

    _check_status = _one_of("status", TASK_STATUSES)


class TaskUpdateRequest(BaseModel):
    title: Optional[ShortText] = None
    status: Optional[str] = None
    due_date: Optional[CallDate] = None

    _check_status = _one_of("status", TASK_STATUSES)


class ProjectResponse(BaseModel):
    id: str
    title: str
    description: Optional[str] = None
    project_type: str
    stage: str
    target_date: Optional[date] = None
    irb_status: Optional[str] = None
    irb_reference: Optional[str] = None
    irb_expiry: Optional[date] = None
    created_at: datetime
    updated_at: datetime
    contributors: list[ProjectContributorResponse] = []
    task_total: int = 0
    task_done: int = 0


class ProjectDetailResponse(ProjectResponse):
    tasks: list[TaskResponse] = []


class ProjectListResponse(BaseModel):
    total: int
    projects: list[ProjectResponse]


class ProjectCreateRequest(BaseModel):
    title: ShortText
    description: Optional[StrictText] = None
    project_type: str = "other"
    stage: str = "idea"
    target_date: Optional[CallDate] = None
    irb_status: Optional[str] = None
    irb_reference: Optional[StrictText] = Field(default=None, max_length=100)
    irb_expiry: Optional[CallDate] = None
    fellow_ids: list[str] = Field(default=[], max_length=200)
    tasks: list[TaskCreateRequest] = Field(default=[], max_length=200)

    _check_project_type = _one_of("project_type", PROJECT_TYPES)
    _check_stage = _one_of("stage", PROJECT_STAGES)
    _check_irb_status = _one_of("irb_status", IRB_STATUSES)


class ProjectUpdateRequest(BaseModel):
    title: Optional[ShortText] = None
    description: Optional[StrictText] = None
    project_type: Optional[str] = None
    stage: Optional[str] = None
    target_date: Optional[CallDate] = None
    irb_status: Optional[str] = None
    irb_reference: Optional[StrictText] = Field(default=None, max_length=100)
    irb_expiry: Optional[CallDate] = None

    _check_project_type = _one_of("project_type", PROJECT_TYPES)
    _check_stage = _one_of("stage", PROJECT_STAGES)
    _check_irb_status = _one_of("irb_status", IRB_STATUSES)


class ProjectContributorsRequest(BaseModel):
    fellow_ids: list[str] = Field(max_length=200)


class ProjectMoveRequest(BaseModel):
    stage: str

    _check_stage = _one_of("stage", PROJECT_STAGES)


class TaskOrderRequest(BaseModel):
    task_ids: list[str] = Field(max_length=2000)


# ── Settings ──────────────────────────────────────────
class AppSettingResponse(BaseModel):
    key: str
    value: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    value_type: Optional[str] = None

    model_config = {"from_attributes": True}


class AppSettingUpdateRequest(BaseModel):
    value: Any


class AppSettingListResponse(BaseModel):
    settings: list[AppSettingResponse]


class SettingsTestResponse(BaseModel):
    success: bool
    message: str


# ── AI Assist ─────────────────────────────────────────
def _check_model_name(value: str) -> str:
    value = value.strip()
    if value and not MODEL_NAME.fullmatch(value):
        raise ValueError("must be the name of a model, without spaces")
    check_text(value, IDENTIFIERS)
    return value


def _check_api_key(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"[\x21-\x7e]*", value):
        raise ValueError("must not contain spaces or special characters. Copy it again")
    return value


class AiSettingsRequest(BaseModel):
    """The AI Assist form. Without ``api_key`` the saved key stays in use, which
    is only possible for the provider and address it was entered for."""

    enabled: bool = True
    provider: Literal[tuple(PROVIDERS)]
    base_url: Optional[HttpUrlStr] = None
    model: Annotated[str, Field(max_length=200), AfterValidator(_check_model_name)] = ""
    api_key: Optional[Annotated[str, Field(max_length=1000), AfterValidator(_check_api_key)]] = None
    timeout_seconds: int = Field(60, ge=5, le=600)
    max_output_tokens: int = Field(2000, ge=100, le=32_000)
    temperature: Optional[float] = Field(None, ge=0, le=2)
    max_article_chars: int = Field(40_000, ge=2_000, le=200_000)
    extra_instructions: Annotated[StrictText, Field(max_length=1000)] = ""


class SummaryRequest(BaseModel):
    kind: Literal["abstract", "article"]


# ── Rotations ─────────────────────────────────────────
class RotationEntry(BaseModel):
    date: date
    fellow_name: str
    rotation: Optional[str] = None
    am: Optional[str] = None
    pm: Optional[str] = None


class RotationScheduleResponse(BaseModel):
    month_label: str
    start_date: date
    end_date: date
    years: list[int]
    source_filename: Optional[str] = None
    uploaded_at: datetime
    fellows: list[str]
    entries: list[RotationEntry]


class EmptyRotationResponse(BaseModel):
    has_schedule: bool = False


class RotationUploadResponse(BaseModel):
    message: str
    month_label: str
    fellow_count: int
    entry_count: int


# ── Audit log ─────────────────────────────────────────
class AuditEntry(BaseModel):
    id: str
    entity: str
    entity_id: Optional[str] = None
    action: str
    actor_role: str
    actor_id: Optional[str] = None  # the person, when it was an own login
    actor_name: Optional[str] = None
    before: Any = None
    after: Any = None
    created_at: datetime


class AuditListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    entries: list[AuditEntry]


# ── Call scheduling (phase 4) ─────────────────────────
CALL_DAY_CLASSES = ["weekday", "weekend", "holiday", "any"]

# Finite: JSON accepts Infinity and NaN, which would break every tally.
ShiftWeight = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
# Keys are CSV cells and are matched exactly on import.
ShiftTypeKey = Annotated[IdentifierText, Field(pattern=r"^[A-Za-z0-9_-]{1,50}$")]


PeopleNeeded = Annotated[int, Field(ge=1, le=50)]
CallLevels = Annotated[list[Annotated[int, Field(ge=1, le=10)]], Field(max_length=10)]
CallGroupIds = Annotated[list[Annotated[str, Field(max_length=36)]], Field(max_length=50)]


class ShiftTypeRuleResponse(BaseModel):
    """Who may take the type from ``starts_on`` (null: from the beginning) until
    the next one. No levels and no groups: everybody."""

    starts_on: Optional[_Date] = None
    levels: list[int]
    group_ids: list[str]


class ShiftTypeResponse(BaseModel):
    """``eligible_levels`` and ``eligible_group_ids`` are today's rule."""

    id: str
    key: str
    name: str
    weight: float
    color: Optional[str] = None
    days: str
    active: bool
    people_needed: int = 1
    eligible_levels: list[int] = []
    eligible_group_ids: list[str] = []
    rules: list[ShiftTypeRuleResponse] = []


class ShiftTypeListResponse(BaseModel):
    shift_types: list[ShiftTypeResponse]


class ShiftTypeCreateRequest(BaseModel):
    """A person needs one of ``eligible_levels`` and one of ``eligible_group_ids``;
    an empty list asks for nothing."""

    key: ShiftTypeKey
    name: ShortText = Field(min_length=1)
    weight: ShiftWeight
    color: Optional[HexColor] = None
    days: str = "any"
    active: bool = True
    people_needed: PeopleNeeded = 1
    eligible_levels: CallLevels = []
    eligible_group_ids: CallGroupIds = []

    _check_days = _one_of("days", CALL_DAY_CLASSES)



class ShiftTypeUpdateRequest(BaseModel):
    key: Optional[ShiftTypeKey] = None
    name: Optional[ShortText] = Field(default=None, min_length=1)
    weight: Optional[ShiftWeight] = None
    color: Optional[HexColor] = None
    days: Optional[str] = None
    active: Optional[bool] = None
    people_needed: Optional[PeopleNeeded] = None
    eligible_levels: Optional[CallLevels] = None
    eligible_group_ids: Optional[CallGroupIds] = None
    # First day of the new levels and groups. Null: from the beginning. Left
    # out: today, or from the beginning when nobody has worked the type yet.
    eligible_from: Optional[CallDate] = None

    _check_days = _one_of("days", CALL_DAY_CLASSES)


# ── Trainee groups and who may take what ──────────────
class GroupMember(BaseModel):
    """In the group between two dates, both included. Null: no limit."""

    fellow_id: Annotated[str, Field(max_length=36)]
    start_date: Optional[CallDate] = None
    end_date: Optional[CallDate] = None

    @model_validator(mode="after")
    def _in_order(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class GroupResponse(BaseModel):
    """``fellow_ids``: everybody in it today, by level or by hand."""

    id: str
    name: str
    color: Optional[str] = None
    levels: list[int]
    members: list[GroupMember]
    fellow_ids: list[str]
    shift_type_keys: list[str]  # that name the group in a rule, past or present


class GroupListResponse(BaseModel):
    groups: list[GroupResponse]


class GroupCreateRequest(BaseModel):
    name: LabelName = Field(min_length=1)
    color: Optional[HexColor] = None
    levels: CallLevels = []
    members: list[GroupMember] = Field(default=[], max_length=1000)


class GroupUpdateRequest(BaseModel):
    """Only the fields sent are changed; ``members`` replaces the whole list."""

    name: Optional[LabelName] = Field(default=None, min_length=1)
    color: Optional[HexColor] = None
    levels: Optional[CallLevels] = None
    members: Optional[list[GroupMember]] = Field(default=None, max_length=1000)


class PoolResponse(BaseModel):
    """Who may take one shift type on the date asked about."""

    shift_type_id: str
    shift_type_key: str
    people_needed: int
    limited: bool  # not open to everybody that day
    fellow_ids: list[str]
    too_few: bool  # fewer people than one day needs


class PoolPerson(BaseModel):
    fellow_id: str
    name: str
    level: Optional[int] = None
    group_ids: list[str]
    # Not available on the date, whatever the shift type.
    time_off: bool
    exempt: bool
    no_call: bool


class PoolListResponse(BaseModel):
    date: _Date
    shift_types: list[PoolResponse]  # the active ones
    people: list[PoolPerson]         # every active trainee, by name
    without_shift_type: list[str]    # who may take none of the active types


class CoverageCell(BaseModel):
    shift_type_key: str
    needed: int
    assigned: int
    open: int


class CoverageDay(BaseModel):
    date: _Date
    shift_types: list[CoverageCell]


class CoverageResponse(BaseModel):
    start: _Date
    end: _Date
    open_total: int
    days: list[CoverageDay]



class CallShiftResponse(BaseModel):
    """``fellow`` works the shift. ``credit_fellow`` is set when it counts for
    somebody else: a covered shift, or one worked as a payback."""

    id: str
    date: _Date
    shift_type_id: str
    shift_type_key: str
    shift_type_name: str
    shift_type_color: Optional[str] = None
    fellow_id: str
    fellow_name: str
    credit_fellow_id: Optional[str] = None
    credit_fellow_name: Optional[str] = None
    note: Optional[str] = None
    reason: Optional[str] = None
    draft: bool = False  # in a month only the chief can see

    @classmethod
    def build(cls, shift, type_row, fellow, **extra):
        credit = shift.credit_fellow
        return cls(
            id=str(shift.id),
            date=shift.date,
            shift_type_id=str(type_row.id),
            shift_type_key=type_row.key,
            shift_type_name=type_row.name,
            shift_type_color=type_row.color,
            fellow_id=str(fellow.id),
            fellow_name=fellow.name,
            credit_fellow_id=str(credit.id) if credit else None,
            credit_fellow_name=credit.name if credit else None,
            note=shift.note,
            reason=shift.reason,
            draft=shift.draft,
            **extra,
        )


class CallShiftListResponse(BaseModel):
    shifts: list[CallShiftResponse]


class CallShiftCreateRequest(BaseModel):
    date: CallDate
    shift_type_id: str
    fellow_id: str
    note: Optional[StrictText] = None


class CallShiftUpdateRequest(BaseModel):
    date: Optional[CallDate] = None
    shift_type_id: Optional[str] = None
    fellow_id: Optional[str] = None
    note: Optional[StrictText] = None


class TallyWarning(BaseModel):
    code: str
    message: str
    dates: list[str]


class CallShiftSaveResponse(CallShiftResponse):
    """A saved shift, with the rotation rules it goes against (never a block)."""

    warnings: list[TallyWarning] = []


class FellowTally(BaseModel):
    """``total`` to ``holiday_shifts`` and ``worked_points`` count the worker;
    ``weighted_points`` and the deltas count the credited fellow. The
    ``expected_`` fields are the fair share, given what the person could take."""

    fellow_id: str
    name: str
    total: int
    by_type: dict[str, int]
    weekend_shifts: int
    weekends_worked: int
    holiday_shifts: int
    weighted_points: float
    worked_points: float
    delta_from_mean: float
    expected_points: float
    delta_from_expected: float
    expected_weekend_shifts: float
    expected_holiday_shifts: float
    exempt_days: int
    level: Optional[int] = None  # on the response's ``as_of``, like group_ids
    group_ids: list[str] = []
    warnings: list[TallyWarning] = []


class TallySummary(BaseModel):
    """The people of one group or level together, on average per person."""

    people: int
    mean_points: float
    mean_expected: float
    mean_weekend_shifts: float
    mean_holiday_shifts: float
    lowest_delta: float   # delta_from_expected of the person furthest below ...
    highest_delta: float  # ... and furthest above their fair share


class TallyLevelSummary(TallySummary):
    level: Optional[int] = None  # null: people without a level


class TallyGroupSummary(TallySummary):
    group_id: str
    name: str


# ── Draft and published months ────────────────────────
class CallMonthRef(BaseModel):
    year: int
    month: int


class CallMonthResponse(CallMonthRef):
    """``backup_week_count`` includes weeks that are only partly in the month."""

    status: str
    shift_count: int
    backup_week_count: int


class CallMonthListResponse(BaseModel):
    months: list[CallMonthResponse]


class CallMonthUpdateRequest(BaseModel):
    status: Literal["draft", "published"]


class TallyResponse(BaseModel):
    """``published_only``: the viewer is not the chief, so drafts are left out.
    It says nothing about whether there are any."""

    start: _Date
    end: _Date
    note: str
    published_only: bool
    draft_months: list[CallMonthRef] = []  # chief only: counted, but still drafts
    # Some shift was not open to everybody: compare with the fair share only.
    pooled: bool = False
    as_of: _Date  # the day levels and groups are shown for
    summary: Optional[TallySummary] = None  # of ``fellows``; null when empty
    by_level: list[TallyLevelSummary] = []  # of everybody, whatever the filter
    by_group: list[TallyGroupSummary] = []
    fellows: list[FellowTally]


class AutofillRequest(BaseModel):
    start: CallDate
    end: CallDate
    shift_type_keys: list[IdentifierText] = Field(default=[], max_length=100)
    fellow_ids: list[str] = Field(default=[], max_length=200)
    weekend_as_block: bool = False


class AutofillAssignment(BaseModel):
    date: CallDate
    shift_type_key: str
    fellow_id: str


class AutofillProposal(AutofillAssignment):
    # Shown before applying. Apply writes its own; a submitted one is ignored.
    reason: str


class UnmetSlot(BaseModel):
    date: _Date
    shift_type_key: str
    reason: str


class RelaxedSlot(BaseModel):
    dates: list[_Date]
    shift_type_key: str
    fellow_id: Optional[str] = None
    constraint: str


class AutofillBalance(BaseModel):
    """Why each candidate got what they got (points, academic year included)."""

    fellow_id: str
    name: str
    history_points: float
    range_points: float
    total_points: float
    target_points: float
    available_days: int
    # Why the other days of the range were closed. A day can count in several.
    time_off_days: int = 0
    exempt_days: int = 0
    no_call_days: int = 0


class DateRange(BaseModel):
    start: _Date
    end: _Date


class UnscheduledFellow(BaseModel):
    fellow_id: str
    name: str
    days: int


class RotationCoverage(BaseModel):
    """Where the rotation rules could not be checked. Empty without rules."""

    rules_active: bool = False
    uncovered_dates: list[DateRange] = []
    unmatched_names: list[str] = []
    fellows_without_schedule: list[UnscheduledFellow] = []


class BrokenPreference(BaseModel):
    fellow_id: str
    name: str
    date: _Date
    shift_type_key: str


class RepeatedHoliday(BrokenPreference):
    holiday: str


class AutofillResponse(BaseModel):
    start: _Date
    end: _Date
    assignments: list[AutofillProposal]
    projected_tally: TallyResponse
    balance: list[AutofillBalance]
    unmet: list[UnmetSlot]
    relaxed: list[RelaxedSlot]
    rotation_coverage: RotationCoverage
    broken_preferences: list[BrokenPreference]
    repeated_holidays: list[RepeatedHoliday]
    months: list[CallMonthResponse]  # before the fill, to choose keep_as_draft


class AutofillApplyRequest(BaseModel):
    assignments: list[AutofillAssignment] = Field(max_length=5000)
    # Make the filled months drafts. Refused if fellows already see shifts there.
    # False never publishes: a month that is a draft stays one.
    keep_as_draft: bool = False


class AutofillApplyResponse(BaseModel):
    created: int
    shifts: list[CallShiftResponse]
    run_id: str
    draft_months: list[CallMonthRef] = []  # the filled months fellows cannot see yet


class AutofillRunResponse(BaseModel):
    """One recorded auto-fill apply: range, count, when, and undo state."""

    id: str
    start_date: _Date
    end_date: _Date
    shift_count: int
    created_at: datetime
    undone_at: Optional[datetime] = None
    draft: bool = False  # touches a draft month

    model_config = {"from_attributes": True}


class AutofillRunListResponse(BaseModel):
    runs: list[AutofillRunResponse]


class AutofillUndoKept(BaseModel):
    """A shift the run wrote that undo did not delete, and why."""

    shift_id: str
    date: _Date
    fellow_name: str
    reason: str


class AutofillUndoResponse(BaseModel):
    deleted: int
    kept: list[AutofillUndoKept]


class HolidayResponse(BaseModel):
    date: _Date
    name: str

    model_config = {"from_attributes": True}


class HolidayListResponse(BaseModel):
    holidays: list[HolidayResponse]


class HolidayAddResponse(BaseModel):
    year: int
    added: int
    skipped: int
    holidays: list[HolidayResponse]


class ImportResponse(BaseModel):
    imported: int
    warnings: list[str] = []  # rows outside somebody's level or group


class HolidayWorker(BaseModel):
    fellow_id: str
    name: str


class HolidayHistoryEntry(BaseModel):
    year: int  # the academic year starting this year
    date: _Date
    fellows: list[HolidayWorker]
    draft: bool = False


class HolidayHistoryRow(BaseModel):
    name: str
    entries: list[HolidayHistoryEntry]


class HolidayHistoryResponse(BaseModel):
    years: list[int]
    holidays: list[HolidayHistoryRow]


# ── Call rules and rather-not dates ───────────────────
def _tidy_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("must not be blank")
    return value


# As written in the rotation CSV: a rotation, an AM/PM session or a person.
ScheduleName = Annotated[ShortText, AfterValidator(_tidy_name)]


class ExemptRotation(BaseModel):
    """Weekend call is assigned independently of rotations, so it is a separate
    choice, off by default. It includes holidays."""

    name: ScheduleName
    exempt_weekdays: bool = True
    exempt_weekends: bool = False

    @model_validator(mode="after")
    def _exempts_something(self):
        if not (self.exempt_weekdays or self.exempt_weekends):
            raise ValueError("choose weekday call, weekend call or both")
        return self


class RotationAliasInput(BaseModel):
    name: ScheduleName
    fellow_id: str


class RotationAliasResponse(BaseModel):
    name: str
    fellow_id: str
    fellow_name: str


class CallRulesResponse(BaseModel):
    exempt_rotations: list[ExemptRotation]
    no_call_sessions: list[str]
    make_up_exempt_call: bool
    preference_day_cap: int
    rotation_aliases: list[RotationAliasResponse]


class CallRulesUpdateRequest(BaseModel):
    """Only the fields sent are changed; a list replaces the whole list."""

    exempt_rotations: Optional[list[ExemptRotation]] = Field(default=None, max_length=200)
    no_call_sessions: Optional[list[ScheduleName]] = Field(default=None, max_length=200)
    make_up_exempt_call: Optional[bool] = None
    preference_day_cap: Optional[int] = Field(default=None, ge=0, le=366)
    rotation_aliases: Optional[list[RotationAliasInput]] = Field(default=None, max_length=500)


class ScheduleNamesResponse(BaseModel):
    """What the chief can choose from, read from the uploaded schedule."""

    has_schedule: bool
    start_date: Optional[_Date] = None
    end_date: Optional[_Date] = None
    rotations: list[str] = []
    sessions: list[str] = []
    unmatched_names: list[str] = []
    fellows_not_in_schedule: list[HolidayWorker] = []
    # Rules that match nothing in this schedule, perhaps because of a new spelling.
    rules_not_in_schedule: list[str] = []


class PreferenceResponse(BaseModel):
    id: str
    fellow_id: str
    fellow_name: str
    start_date: _Date
    end_date: _Date
    note: Optional[str] = None
    created_at: datetime


class PreferenceListResponse(BaseModel):
    day_cap: int
    preferences: list[PreferenceResponse]


class PreferenceCreateRequest(BaseModel):
    fellow_id: str
    start_date: CallDate
    end_date: CallDate
    note: Optional[StrictText] = None


# ── Weekly backup person (spec: phase B.9) ───────────
class BackupWeekResponse(BaseModel):
    id: str
    week_start: _Date
    week_end: _Date
    fellow_id: str
    fellow_name: str
    draft: bool = False  # any of its days is in a draft month


class BackupWeekListResponse(BaseModel):
    enabled: bool
    weeks: list[BackupWeekResponse]


class BackupWeekCreateRequest(BaseModel):
    week_start: CallDate
    fellow_id: str


class BackupFillRequest(BaseModel):
    start: CallDate
    end: CallDate


class BackupFillResponse(BaseModel):
    filled: list[BackupWeekResponse]
    unfilled: list[_Date]


# ── Covers and paybacks ───────────────────────────────
PAYBACK_STATUSES = ["owed", "repaid", "forgiven"]
PAYBACK_REASONS = ["sick", "emergency", "other"]


class CoverRequest(BaseModel):
    coverer_fellow_id: str
    payback_owed: bool = True
    reason: str = "other"
    note: Optional[StrictText] = None
    override_time_off: bool = False
    override_eligibility: bool = False

    _check_reason = _one_of("reason", PAYBACK_REASONS)


class PaybackApplyRequest(BaseModel):
    shift_id: str
    # A debt is repaid with the same shift type unless the chief says otherwise.
    override_shift_type: bool = False
    override_time_off: bool = False
    override_eligibility: bool = False


class PaybackResponse(BaseModel):
    """``reason`` and ``note`` are null for a fellow session."""

    id: str
    debtor_fellow_id: str
    debtor_name: str
    creditor_fellow_id: str
    creditor_name: str
    covered_date: _Date
    shift_type_id: Optional[str] = None
    shift_type_key: str
    shift_type_name: str
    cover_shift_id: Optional[str] = None
    repay_shift_id: Optional[str] = None
    status: str
    reason: Optional[str] = None
    note: Optional[str] = None
    created_at: datetime
    repay_date: Optional[_Date] = None
    settled_at: Optional[datetime] = None
    draft: bool = False  # the covered date or one of its shifts is in a draft month
    repay_draft: bool = False  # the repaying shift is: fellows still see the debt as owed


class PaybackBalance(BaseModel):
    """Open debts, counted in shifts per shift type key."""

    fellow_id: str
    name: str
    owes: dict[str, int]
    owes_total: int
    is_owed: dict[str, int]
    is_owed_total: int


class PaybackListResponse(BaseModel):
    paybacks: list[PaybackResponse]
    balances: list[PaybackBalance]


class PaybackChangeResponse(BaseModel):
    """What a cover, payback or undo changed. ``payback`` is null when none exists."""

    payback: Optional[PaybackResponse] = None
    shift: Optional[CallShiftResponse] = None
    warnings: list[TallyWarning] = []
    note: str = SCHEDULING_NOTE


class PaybackOption(BaseModel):
    shift: CallShiftResponse
    same_type: bool
    debtor_time_off: bool
    debtor_eligible: bool = True
    warnings: list[TallyWarning] = []


class PaybackOptionsResponse(BaseModel):
    options: list[PaybackOption]
    note: str = SCHEDULING_NOTE


# ── Requests: time off and swaps (phase 5) ────────────
TIME_OFF_KINDS = ["vacation", "sick", "conference", "interview", "other"]
REQUEST_STATUSES = ["pending", "approved", "denied", "cancelled"]
DECISIONS = ["approved", "denied"]
# A request may span at most this many days (inclusive of both ends).
MAX_REQUEST_DAYS = 366


class TimeOffResponse(BaseModel):
    id: str
    fellow_id: str
    fellow_name: str
    start_date: _Date
    end_date: _Date
    kind: str
    status: str
    note: Optional[str] = None
    created_at: datetime
    decided_at: Optional[datetime] = None


class TimeOffListResponse(BaseModel):
    time_off: list[TimeOffResponse]


class TimeOffCreateRequest(BaseModel):
    fellow_id: str
    start_date: CallDate
    end_date: CallDate
    kind: str = "other"
    note: Optional[StrictText] = None

    _check_kind = _one_of("kind", TIME_OFF_KINDS)


class TimeOffDecisionRequest(BaseModel):
    decision: str

    _check_decision = _one_of("decision", DECISIONS)


class TimeOffDecisionResponse(BaseModel):
    """The decided request plus the call shifts that fall inside it.

    ``conflicts`` is only filled for an approval: the chief sees exactly
    which shifts to move or delete now that the days are approved off.
    """

    request: TimeOffResponse
    conflicts: list[CallShiftResponse] = []


class SwapResponse(BaseModel):
    id: str
    shift_id: str
    shift_date: _Date
    shift_type_key: str
    shift_type_name: str
    from_fellow_id: str
    from_fellow_name: str
    # Null while a give-away (spec B.7) waits for the chief to pick a receiver.
    to_fellow_id: Optional[str] = None
    to_fellow_name: Optional[str] = None
    status: str
    note: Optional[str] = None
    created_at: datetime
    decided_at: Optional[datetime] = None
    draft: bool = False


class SwapListResponse(BaseModel):
    swaps: list[SwapResponse]


class SwapCreateRequest(BaseModel):
    shift_id: str
    # Omitted for a give-away: the chief picks the receiver when approving.
    to_fellow_id: Optional[str] = None
    note: Optional[StrictText] = None


class SwapDecisionRequest(BaseModel):
    decision: str
    # Approving over the target's approved time off needs this explicit flag.
    override_time_off: bool = False
    # So does a target whose level or group may not take the shift.
    override_eligibility: bool = False
    # Required to approve a give-away; ignored for a request that has one.
    to_fellow_id: Optional[str] = None
    # Give-away only: the giver owes the receiver one back (default off).
    create_payback: bool = False

    _check_decision = _one_of("decision", DECISIONS)


class SwapPreviewResponse(BaseModel):
    """The scheduling checks approving the swap would newly add."""

    request_id: str
    fellow_id: str
    fellow_name: str
    shift_date: _Date
    shift_type_key: str
    shift_type_name: str
    warnings: list[TallyWarning] = []
    note: str


# ── Conferences ───────────────────────────────────────
ConferenceTemplate = Literal["journal_club", "mm", "didactic", "radiology", "pathology",
                             "grand_rounds", "board_review", "research_meeting", "blank"]
Recurrence = Literal["none", "weekly", "monthly"]
MonthWeek = Literal[1, 2, 3, 4, -1]  # -1: the last one
SessionKind = Literal["meeting", "deadline", "other"]
SeriesName = Annotated[StrictText, Field(min_length=1, max_length=100)]
TrainingLevel = Annotated[int, Field(ge=1, le=10)]
MAX_CONFERENCE_DATES = 200


class ConferenceTemplateResponse(BaseModel):
    key: str
    name: str
    color: str
    description: str
    recurrence: str
    interval_weeks: int
    presenters_per_session: int
    trainees_can_edit: bool
    trainees_can_schedule: bool
    articles_enabled: bool


class ConferenceTemplateListResponse(BaseModel):
    templates: list[ConferenceTemplateResponse]


class ConferenceSeriesResponse(BaseModel):
    id: str
    name: str
    template: str
    color: str
    description: Optional[str] = None
    start_time: Optional[time] = None
    location: Optional[str] = None
    recurrence: str
    interval_weeks: int
    weekday: Optional[int] = None  # 0 = Monday
    month_week: Optional[int] = None
    start_date: Optional[_Date] = None
    end_date: Optional[_Date] = None
    presenters_per_session: int
    eligible_levels: list[int] = []
    trainees_can_edit: bool
    trainees_can_schedule: bool
    articles_enabled: bool
    archived: bool
    created_at: datetime
    session_count: int = 0  # scheduled ones, past and future
    next_date: Optional[_Date] = None


class ConferenceSeriesListResponse(BaseModel):
    series: list[ConferenceSeriesResponse]


class ConferenceSeriesCreateRequest(BaseModel):
    """Whatever is left out comes from the template."""

    template: ConferenceTemplate = "blank"
    name: Optional[SeriesName] = None
    color: Optional[HexColor] = None
    description: Optional[StrictText] = Field(default=None, max_length=2000)
    start_time: Optional[time] = None
    location: Optional[ShortText] = None
    recurrence: Optional[Recurrence] = None
    interval_weeks: Optional[int] = Field(default=None, ge=1, le=12)
    weekday: Optional[int] = Field(default=None, ge=0, le=6)
    month_week: Optional[MonthWeek] = None
    start_date: Optional[CallDate] = None
    end_date: Optional[CallDate] = None
    presenters_per_session: Optional[int] = Field(default=None, ge=0, le=10)
    eligible_levels: list[TrainingLevel] = Field(default=[], max_length=10)
    trainees_can_edit: Optional[bool] = None
    trainees_can_schedule: Optional[bool] = None
    articles_enabled: Optional[bool] = None
    # Picked by hand, with or without a rule.
    dates: list[CallDate] = Field(default=[], max_length=MAX_CONFERENCE_DATES)


class ConferenceSeriesUpdateRequest(BaseModel):
    name: Optional[SeriesName] = None
    color: Optional[HexColor] = None
    description: Optional[StrictText] = Field(default=None, max_length=2000)
    start_time: Optional[time] = None
    location: Optional[ShortText] = None
    recurrence: Optional[Recurrence] = None
    interval_weeks: Optional[int] = Field(default=None, ge=1, le=12)
    weekday: Optional[int] = Field(default=None, ge=0, le=6)
    month_week: Optional[MonthWeek] = None
    start_date: Optional[CallDate] = None
    end_date: Optional[CallDate] = None
    presenters_per_session: Optional[int] = Field(default=None, ge=0, le=10)
    eligible_levels: Optional[list[TrainingLevel]] = Field(default=None, max_length=10)
    trainees_can_edit: Optional[bool] = None
    trainees_can_schedule: Optional[bool] = None
    articles_enabled: Optional[bool] = None
    archived: Optional[bool] = None
    # Sessions before this date stay as they are. Today if left out.
    apply_from: Optional[CallDate] = None
    preview: bool = False


class ConferencePresenterInput(BaseModel):
    """Somebody on the people list by id, or anybody else by name."""

    fellow_id: Optional[str] = None
    name: Optional[PersonName] = None

    @model_validator(mode="after")
    def _one_of_them(self):
        if bool(self.fellow_id) == bool(self.name):
            raise ValueError("give either a fellow_id or a name")
        return self


class ConferenceLinkInput(BaseModel):
    title: ShortText = Field(min_length=1)
    url: HttpsUrlStr


class ConferencePresenterResponse(BaseModel):
    fellow_id: Optional[str] = None  # null: not in the people list, only a name
    name: str
    role: Optional[str] = None
    on_time_off: bool = False


class ConferenceLinkResponse(BaseModel):
    title: str
    url: str


class ConferenceArticleResponse(BaseModel):
    id: str
    title: str
    doi: Optional[str] = None
    pdf_url: Optional[str] = None


class ConferenceSessionResponse(BaseModel):
    id: str
    series_id: Optional[str] = None
    series_name: Optional[str] = None
    color: Optional[str] = None
    kind: Optional[str] = None  # only without a series
    date: _Date
    rule_date: Optional[_Date] = None  # the date the rule gave it; null when added by hand
    start_time: Optional[time] = None
    location: Optional[str] = None
    title: Optional[str] = None
    display_title: str  # title, else the article's, else the conference's name
    note: Optional[str] = None
    status: str
    holiday: Optional[str] = None
    presenters: list[ConferencePresenterResponse] = []
    open_places: int = 0
    links: list[ConferenceLinkResponse] = []
    articles: list[ConferenceArticleResponse] = []
    can_edit: list[str] = []  # fields the caller may change
    created_at: datetime
    updated_at: Optional[datetime] = None


class ConferenceSessionListResponse(BaseModel):
    sessions: list[ConferenceSessionResponse]


class ConferenceSessionCreateRequest(BaseModel):
    """One session per date, all with the same details."""

    series_id: Optional[str] = None
    kind: SessionKind = "other"  # only without a series
    dates: list[CallDate] = Field(min_length=1, max_length=MAX_CONFERENCE_DATES)
    start_time: Optional[time] = None
    location: Optional[ShortText] = None
    title: Optional[ShortText] = None
    note: Optional[StrictText] = None
    presenters: list[ConferencePresenterInput] = Field(default=[], max_length=20)
    links: list[ConferenceLinkInput] = Field(default=[], max_length=20)
    article_ids: list[str] = Field(default=[], max_length=20)
    same_day: bool = False  # add it even if that date already has a session


class ConferenceSessionCreateResponse(BaseModel):
    sessions: list[ConferenceSessionResponse]
    left_out: list[_Date]  # dates that already had a session


class ConferenceSessionUpdateRequest(BaseModel):
    date: Optional[CallDate] = None
    start_time: Optional[time] = None
    location: Optional[ShortText] = None
    title: Optional[ShortText] = None
    note: Optional[StrictText] = None
    status: Optional[Literal["scheduled", "cancelled"]] = None
    presenters: Optional[list[ConferencePresenterInput]] = Field(default=None, max_length=20)
    links: Optional[list[ConferenceLinkInput]] = Field(default=None, max_length=20)
    article_ids: Optional[list[str]] = Field(default=None, max_length=20)
    series_id: Optional[str] = None
    kind: Optional[SessionKind] = None


class ConferenceFromHereRequest(BaseModel):
    date: Optional[CallDate] = None
    start_time: Optional[time] = None
    location: Optional[ShortText] = None
    preview: bool = False


class ConferenceMove(BaseModel):
    """One session that gets another date."""

    session_id: str
    title: str
    presenters: list[str]
    from_date: _Date
    to_date: Optional[_Date] = None  # null: no date left for it, see needs_date
    from_start_time: Optional[time] = None
    to_start_time: Optional[time] = None
    from_location: Optional[str] = None
    to_location: Optional[str] = None
    holiday: Optional[str] = None  # on the new date
    on_time_off: list[str] = []  # presenters who are away on the new date


class ConferenceKept(BaseModel):
    session_id: str
    title: str
    presenters: list[str]
    date: _Date


class ConferenceHolidayFlag(BaseModel):
    session_id: str
    date: _Date
    name: str


class ConferenceSeriesChangeResponse(BaseModel):
    """A series, and what saving it did (or, in a preview, would do)."""

    preview: bool
    series: ConferenceSeriesResponse
    created: list[_Date]
    moved: list[ConferenceMove]
    updated: int  # sessions that only got another time or place
    removed: list[_Date]  # sessions nobody had filled in
    kept: list[ConferenceKept]  # filled in, no longer on the rule, left where they are
    holidays: list[ConferenceHolidayFlag]  # upcoming sessions on a holiday


class ConferencePushRequest(BaseModel):
    new_date: Optional[CallDate] = None  # null: cancel the session
    extra_date: Optional[CallDate] = None  # for the last talk, when the rule has no more dates
    plan_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{16}$")


class ConferenceAbsorbed(BaseModel):
    """The open session that takes up the shift. Its note and links stay with the date."""

    session_id: str
    date: _Date
    note: Optional[str] = None
    links: int = 0


class ConferencePushPlanResponse(BaseModel):
    plan_id: str
    pushes_others: bool  # false: only this session is affected
    cancelled_date: Optional[_Date] = None
    freed_date: Optional[_Date] = None  # a move leaves no session on this date
    moves: list[ConferenceMove]
    absorbed: Optional[ConferenceAbsorbed] = None
    added_date: Optional[_Date] = None  # a new date at the end, for the last talk
    needs_date: bool  # true: send extra_date, applying is refused without


class ConferencePushResponse(BaseModel):
    id: str
    series_id: str
    from_date: _Date
    new_date: Optional[_Date] = None
    moved_count: int
    created_at: datetime
    undone_at: Optional[datetime] = None


class ConferencePushAppliedResponse(BaseModel):
    push: Optional[ConferencePushResponse] = None  # null: nobody else moved, nothing to undo
    cancelled_session_id: Optional[str] = None
    sessions: list[ConferenceSessionResponse]  # the ones that moved


class ConferencePushListResponse(BaseModel):
    pushes: list[ConferencePushResponse]


class ConferenceSuggestRequest(BaseModel):
    start: Optional[CallDate] = None
    end: Optional[CallDate] = None


class ConferenceSuggestion(BaseModel):
    session_id: str
    date: _Date
    fellow_id: str
    name: str
    turns_this_year: int  # in this series, before this one
    last_turn: Optional[_Date] = None
    holiday: Optional[str] = None


class ConferenceSuggestResponse(BaseModel):
    start: _Date
    end: _Date
    suggestions: list[ConferenceSuggestion]
    still_open: list[ConferenceKept]  # nobody eligible and available for every place


class ConferenceAssignmentInput(BaseModel):
    session_id: str
    fellow_id: str


class ConferenceAssignRequest(BaseModel):
    assignments: list[ConferenceAssignmentInput] = Field(min_length=1, max_length=1000)


class ConferenceTallyRow(BaseModel):
    fellow_id: Optional[str] = None
    name: str
    eligible: bool
    presented: int  # today included
    upcoming: int
    total: int
    last_date: Optional[_Date] = None
    next_date: Optional[_Date] = None
    by_series: dict[str, int] = {}  # series id, or "none"


class ConferenceTallyResponse(BaseModel):
    start: _Date
    end: _Date
    series_id: Optional[str] = None
    rows: list[ConferenceTallyRow]  # every active trainee
    others: list[ConferenceTallyRow]  # anyone else who presented


# ── Events, announcements, resources, dashboard, feed (phase 5b) ──
EVENT_KINDS = ["journal_club", "mm", "didactic", "board_review", "meeting", "deadline", "other"]
# Weekly repeats on create: the first occurrence plus this many more, so 53 is refused.
MAX_EVENT_REPEATS = 52


class EventResponse(BaseModel):
    id: str
    date: _Date
    start_time: Optional[time] = None
    title: str
    kind: str
    presenter_fellow_id: Optional[str] = None
    presenter_name: Optional[str] = None
    location: Optional[str] = None
    note: Optional[str] = None
    created_at: datetime


class EventListResponse(BaseModel):
    events: list[EventResponse]


class EventCreateRequest(BaseModel):
    date: CallDate
    start_time: Optional[time] = None
    title: ShortText = Field(min_length=1)
    kind: str = "other"
    presenter_fellow_id: Optional[str] = None
    location: Optional[ShortText] = None
    note: Optional[StrictText] = None
    # Weekly repeats on create: total number of weekly occurrences (1 = single), max 52.
    repeats: int = Field(1, ge=1, le=MAX_EVENT_REPEATS)

    _check_kind = _one_of("kind", EVENT_KINDS)


class EventUpdateRequest(BaseModel):
    date: Optional[CallDate] = None
    start_time: Optional[time] = None
    title: Optional[ShortText] = Field(default=None, min_length=1)
    kind: Optional[str] = None
    presenter_fellow_id: Optional[str] = None
    location: Optional[ShortText] = None
    note: Optional[StrictText] = None

    _check_kind = _one_of("kind", EVENT_KINDS)


class PresenterTallyRow(BaseModel):
    fellow_id: str
    name: str
    presentations: int
    events: int
    total: int


class PresenterTallyResponse(BaseModel):
    start: _Date
    end: _Date
    note: str
    fellows: list[PresenterTallyRow]


class AnnouncementResponse(BaseModel):
    id: str
    title: str
    body: str
    pinned: bool
    expires_on: Optional[_Date] = None
    created_at: datetime


class AnnouncementListResponse(BaseModel):
    announcements: list[AnnouncementResponse]


class AnnouncementCreateRequest(BaseModel):
    title: ShortText = Field(min_length=1)
    body: StrictText = Field(min_length=1)
    pinned: bool = False
    expires_on: Optional[CallDate] = None


class AnnouncementUpdateRequest(BaseModel):
    title: Optional[ShortText] = Field(default=None, min_length=1)
    body: Optional[StrictText] = Field(default=None, min_length=1)
    pinned: Optional[bool] = None
    expires_on: Optional[CallDate] = None


class ResourceResponse(BaseModel):
    id: str
    title: str
    url: str
    category: Optional[str] = None
    created_at: datetime


class ResourceListResponse(BaseModel):
    resources: list[ResourceResponse]


class ResourceCreateRequest(BaseModel):
    title: ShortText = Field(min_length=1)
    url: HttpUrlStr
    category: Optional[ShortText] = None


class ResourceUpdateRequest(BaseModel):
    title: Optional[ShortText] = Field(default=None, min_length=1)
    url: Optional[HttpUrlStr] = None
    category: Optional[ShortText] = None


# Dashboard: one response for the home page.
class DashboardShift(BaseModel):
    """A call shift as shown on the dashboard (fellow + shift type)."""

    id: str
    date: _Date
    shift_type_key: str
    shift_type_name: str
    shift_type_color: Optional[str] = None
    fellow_id: str
    fellow_name: str
    draft: bool = False


class DashboardEvent(BaseModel):
    """One conference session. ``kind`` and ``event_kind`` are the first version's words."""

    id: str
    series_id: Optional[str] = None
    series_name: Optional[str] = None
    color: Optional[str] = None
    holiday: Optional[str] = None
    date: _Date
    kind: str  # "event" or "presentation"
    title: str
    event_kind: Optional[str] = None
    start_time: Optional[time] = None
    location: Optional[str] = None
    presenter_name: Optional[str] = None


class DashboardAnnouncement(BaseModel):
    id: str
    title: str
    body: str
    pinned: bool
    expires_on: Optional[_Date] = None


class DashboardProjectTarget(BaseModel):
    id: str
    title: str
    stage: str
    target_date: _Date


class DashboardRotationEntry(BaseModel):
    date: _Date
    fellow_name: str
    rotation: Optional[str] = None
    am: Optional[str] = None
    pm: Optional[str] = None


class DashboardBackup(BaseModel):
    """The weekly backup person, only present while the chief has backup on."""

    week_start: _Date
    week_end: _Date
    fellow_id: str
    fellow_name: str
    draft: bool = False


class DashboardResponse(BaseModel):
    today: _Date
    on_call_today: list[DashboardShift]
    next_weekend: list[DashboardShift]
    next_weekend_start: _Date
    upcoming: list[DashboardEvent]
    rotations_today: list[DashboardRotationEntry]
    announcements: list[DashboardAnnouncement]
    project_targets: list[DashboardProjectTarget]
    pending_time_off: int
    pending_swaps: int
    pending_documents: int  # uploads on hold; 0 for everybody but the chief
    fellow_shifts: list[DashboardShift]  # the requested fellow's next 5, empty otherwise
    backup: Optional[DashboardBackup] = None  # null unless backup is enabled


# ── Documents ─────────────────────────────────────────
RecordId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
FolderName = Annotated[StrictText, Field(max_length=100), AfterValidator(_tidy_name)]
# Uploads are checked and asked about; a name typed here can simply be corrected.
DocumentName = Annotated[IdentifierText, Field(max_length=200), AfterValidator(_tidy_name)]


class DocumentFolderCreateRequest(BaseModel):
    name: FolderName
    parent_id: Optional[RecordId] = None  # null: at the top


class DocumentFolderUpdateRequest(BaseModel):
    name: Optional[FolderName] = None
    parent_id: Optional[RecordId] = None


class DocumentFileUpdateRequest(BaseModel):
    name: Optional[DocumentName] = None
    folder_id: Optional[RecordId] = None


class DocumentFolderResponse(BaseModel):
    id: str
    name: str
    parent_id: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class DocumentCheckResponse(BaseModel):
    """What the patient-information check could say, in words for the chief."""

    status: Literal["clear", "partial", "unchecked", "flagged"]
    found: list[str]  # kinds, never the text that was found
    notes: list[str]  # what was not checked, and why


class DocumentUploaderResponse(BaseModel):
    role: str
    name: Optional[str] = None  # null behind a shared login


class DocumentFileResponse(BaseModel):
    id: str
    folder_id: Optional[str] = None
    name: str
    size_bytes: int
    is_pdf: bool
    created_at: datetime
    check: Optional[DocumentCheckResponse] = None  # chief, and whoever just uploaded it
    uploader: Optional[DocumentUploaderResponse] = None  # chief only


class DocumentHeldResponse(BaseModel):
    """A flagged file that waits for the chief's "Cancel" or "Upload anyway"."""

    id: str
    folder_id: Optional[str] = None
    name: Optional[str] = None  # null when the name itself holds an identifier
    extension: str
    size_bytes: int
    created_at: datetime
    expires_at: datetime  # deleted then, if nobody decides
    check: DocumentCheckResponse
    uploader: DocumentUploaderResponse


class DocumentListResponse(BaseModel):
    folders: list[DocumentFolderResponse]
    files: list[DocumentFileResponse]
    held: list[DocumentHeldResponse]  # empty for everybody but the chief
    can_upload: bool
    trainees_can_upload: bool
    max_file_mb: int
    max_depth: int


class DocumentUploadResponse(BaseModel):
    """Exactly one of the two."""

    file: Optional[DocumentFileResponse] = None
    held: Optional[DocumentHeldResponse] = None


class StorageLimitsRequest(BaseModel):
    max_file_mb: Annotated[int, Field(ge=1, le=FILE_CEILING_MB)]
    max_total_mb: Annotated[int, Field(ge=1, le=TOTAL_CEILING_MB)]

    @model_validator(mode="after")
    def _one_file_fits(self):
        if self.max_file_mb > self.max_total_mb:
            raise ValueError("the largest file cannot be larger than the total storage")
        return self


class StorageResponse(BaseModel):
    max_file_mb: int
    max_total_mb: int
    file_ceiling_mb: int
    total_ceiling_mb: int
    library_bytes: int
    documents_bytes: int
    disk_free_bytes: int  # what uploads may still use of the disk
    trainee_bytes: int  # documents uploaded by trainees; part of documents_bytes
    trainee_max_bytes: int


class FeedTokenResponse(BaseModel):
    """The plaintext token, returned exactly once by POST /api/feed/token."""

    token: str
    feed_url: str


class FeedStatusResponse(BaseModel):
    exists: bool
    created_at: Optional[datetime] = None


class FeedRevokeResponse(BaseModel):
    message: str
