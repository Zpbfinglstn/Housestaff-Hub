import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship, validates

from database import Base


class Article(Base):
    __tablename__ = "articles"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(Text, nullable=False)
    abstract = Column(Text, nullable=False)
    pdf_url = Column(Text, nullable=True)
    doi = Column(String, unique=True, nullable=True)
    is_recommended = Column(Boolean, default=False)
    is_required = Column(Boolean, default=False)
    status = Column(String(20), default="proposed", nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'assigned', 'presented', 'in_pool')",
            name="check_article_status",
        ),
    )

    conference_sessions = relationship(
        "ConferenceSession", secondary="conference_session_articles", viewonly=True,
        order_by="ConferenceSession.date")
    documents = relationship("Document", back_populates="article", cascade="all, delete-orphan")
    uploads = relationship("Upload", back_populates="article")
    labels = relationship("ArticleLabel", back_populates="article", cascade="all, delete-orphan")
    summaries = relationship("ArticleSummary", back_populates="article", cascade="all, delete-orphan")


class ArticleSummary(Base):
    """What an AI model wrote about an article: at most one per kind.

    ``source`` is a hash of what was summarized, to tell when that changed.
    """

    __tablename__ = "article_summaries"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    article_id = Column(String(36), ForeignKey("articles.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(10), nullable=False)
    text = Column(Text, nullable=False)
    provider = Column(Text, nullable=False)  # as shown to people
    model = Column(Text, nullable=False)
    input_cut = Column(Boolean, nullable=False, default=False)  # only the beginning was read
    output_cut = Column(Boolean, nullable=False, default=False)  # stopped at the length limit
    source = Column(String(64), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint("kind IN ('abstract', 'article')", name="check_article_summary_kind"),
        UniqueConstraint("article_id", "kind", name="uq_article_summary"),
    )

    article = relationship("Article", back_populates="summaries")


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    article_id = Column(String(36), ForeignKey("articles.id", ondelete="CASCADE"), nullable=False)
    chunk_text = Column(Text, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    # Embedding vector as a JSON list of floats (cosine similarity is computed
    # in Python; no vector extension required). NULL until embeddings are generated.
    embedding = Column(Text, nullable=True)

    article = relationship("Article", back_populates="documents")


class Upload(Base):
    __tablename__ = "uploads"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(Text, nullable=False)
    file_type = Column(String, nullable=False)
    uploaded_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    related_article_id = Column(String(36), ForeignKey("articles.id"), nullable=True)

    article = relationship("Article", back_populates="uploads")


class Fellow(Base):
    """A person known to the team.

    ``role`` distinguishes the program's trainees (``fellow``) from others
    (resident, attending, other). Anyone may present; only trainees are suggested.
    ``training_year`` is the level on the day ``training_year_as_of``; the level
    today is computed. Read both through ``services/people.py`` only.
    """

    __tablename__ = "fellows"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(Text, nullable=False, unique=True)
    role = Column(String(20), nullable=False, default="fellow")
    active = Column(Boolean, nullable=False, default=True)
    training_year = Column(Integer, nullable=True)
    training_year_as_of = Column(Date, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "role IN ('fellow', 'resident', 'attending', 'other')",
            name="check_fellow_role",
        ),
    )


class Label(Base):
    __tablename__ = "labels"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(100), nullable=False, unique=True)
    label_type = Column(String(10), nullable=False, default="custom")  # 'system' or 'custom'
    color = Column(String(7), nullable=True)  # hex color like #FF5722
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    articles = relationship("ArticleLabel", back_populates="label", cascade="all, delete-orphan")


class ArticleLabel(Base):
    __tablename__ = "article_labels"

    article_id = Column(String(36), ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True)
    label_id = Column(String(36), ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True)
    source = Column(String(10), default="manual", nullable=False)  # 'ai' or 'manual'

    article = relationship("Article", back_populates="labels")
    label = relationship("Label", back_populates="articles")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True, unique=True)
    value = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=True)
    value_type = Column(String(20), nullable=True)
    is_secret = Column(Boolean, default=False)


class AiSettings(Base):
    """The AI provider a chief chose: one row, absent until one is saved.

    The key is not here on purpose; see services/ai_config.py.
    """

    __tablename__ = "ai_settings"

    id = Column(Integer, primary_key=True, default=1)
    enabled = Column(Boolean, nullable=False)
    provider = Column(String(20), nullable=False)
    base_url = Column(Text, nullable=False)
    model = Column(Text, nullable=False)
    timeout_seconds = Column(Integer, nullable=False)
    max_output_tokens = Column(Integer, nullable=False)
    temperature = Column(Float, nullable=True)  # empty: the provider's default
    max_article_chars = Column(Integer, nullable=False)
    extra_instructions = Column(Text, nullable=False)

    __table_args__ = (CheckConstraint("id = 1", name="check_ai_settings_single_row"),)


class AuthCredential(Base):
    """The shared password of one role (``chief`` or ``fellow``).

    ``token_version`` is embedded in every session; bumping it (on password
    change) ends all sessions of that role.
    """

    __tablename__ = "auth_credentials"

    role = Column(String(20), primary_key=True)
    password_hash = Column(Text, nullable=False)
    token_version = Column(Integer, nullable=False, default=1)
    updated_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint("role IN ('chief', 'fellow')", name="check_auth_role"),
    )


class Account(Base):
    """One person's own login, beside the two shared ones. Optional.

    ``role`` is what the login may do (``chief`` or ``fellow``), whatever the
    person is in the people list. There is no password until the person has used
    their one-time code; only the code's SHA-256 is kept. ``token_version`` works
    as in ``AuthCredential``, for this login alone.
    """

    __tablename__ = "accounts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"),
                       nullable=False, unique=True)
    role = Column(String(20), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    password_hash = Column(Text, nullable=True)
    token_version = Column(Integer, nullable=False)
    invite_hash = Column(String(64), nullable=True, unique=True)
    invite_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint("role IN ('chief', 'fellow')", name="check_account_role"),
    )

    person = relationship("Fellow", lazy="joined")


class RotationSchedule(Base):
    """The single currently-uploaded clinical rotation schedule.

    A new upload deletes all existing rows and inserts this one, so at most
    one row is ever present (the "current" schedule). The parsed structure
    lives in ``schedule_json`` as a JSON document:
    ``{month_label, years, start_date, end_date, fellows, entries}``.

    ``earlier_entries_json`` keeps the entries of replaced schedules that lie
    before this one. Without them, exempt days from earlier in the academic
    year would be forgotten at every upload, and auto-fill would catch up call
    that the chief decided is not made up.
    """

    __tablename__ = "rotation_schedules"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    month_label = Column(String(100), nullable=False)  # e.g. "August–October 2025/2026"
    year = Column(Integer, nullable=False)  # year of the first date in the schedule
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    schedule_json = Column(Text, nullable=False)
    earlier_entries_json = Column(Text, nullable=False, default="[]")
    source_filename = Column(Text, nullable=True)
    uploaded_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)


class Project(Base):
    """A research project (case report, study, QI project, ...).

    ``stage`` is the Kanban column the project card sits in; case reports
    simply skip the ``analysis`` stage, and QI projects reuse ``approvals``
    for QI-committee review. The IRB block (``irb_status``/``irb_reference``/
    ``irb_expiry``) is independent of stage.
    """

    __tablename__ = "projects"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    project_type = Column(String(30), nullable=False, default="other")
    stage = Column(String(30), nullable=False, default="idea")
    target_date = Column(Date, nullable=True)
    irb_status = Column(String(20), nullable=True)
    irb_reference = Column(String(100), nullable=True)
    irb_expiry = Column(Date, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "project_type IN ('qi', 'case_report', 'retrospective_study', 'prospective_study', 'other')",
            name="check_project_type",
        ),
        CheckConstraint(
            "stage IN ('idea', 'approvals', 'data_collection', 'analysis', 'writing', 'submitted', 'complete')",
            name="check_project_stage",
        ),
        CheckConstraint(
            "irb_status IN ('not_required', 'not_submitted', 'pending', 'approved', 'exempt', 'expired')",
            name="check_project_irb_status",
        ),
    )

    contributors = relationship(
        "ProjectContributor",
        back_populates="project",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    tasks = relationship(
        "Task", back_populates="project", cascade="all, delete-orphan", lazy="selectin"
    )


class ProjectContributor(Base):
    """Links a project to a person (fellow, resident, attending, or other)."""

    __tablename__ = "project_contributors"

    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), primary_key=True)

    project = relationship("Project", back_populates="contributors")
    fellow = relationship("Fellow", lazy="selectin")


class Task(Base):
    """A to-do item on a project, ordered by ``sort_order``."""

    __tablename__ = "tasks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    title = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="todo")
    due_date = Column(Date, nullable=True)
    sort_order = Column(Integer, default=0, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('todo', 'doing', 'done')",
            name="check_task_status",
        ),
    )

    project = relationship("Project", back_populates="tasks")


class AuditLog(Base):
    """Append-only change log for user-visible data (API-only, no UI).

    ``entity`` names the collection (article, presentation, label, fellow,
    setting, project, task, rotation, upload, ...); ``action`` is one of
    ``create`` / ``update`` / ``delete`` / ``replace``; ``before`` / ``after``
    hold the JSON-serialized state so a mistaken change can be undone from the
    log alone. ``actor_role`` is ``chief``, ``fellow``, ``anonymous`` (failed
    logins) or ``system`` (startup and ``manage`` commands). ``actor_id`` and
    ``actor_name`` say who it was when they used their own login. The name is a
    copy, so it survives the person; behind a shared login both are empty.
    """

    __tablename__ = "audit_log"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity = Column(String(50), nullable=False, index=True)
    entity_id = Column(String(36), nullable=True)
    action = Column(String(20), nullable=False)
    actor_role = Column(String(20), nullable=False, default="system")
    actor_id = Column(String(36), nullable=True)
    actor_name = Column(Text, nullable=True)
    before = Column(Text, nullable=True)
    after = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False, index=True)


class ShiftType(Base):
    """A kind of call shift and how heavily it weighs in the equity tally.

    ``days`` says which calendar days the type may cover: ``weekday``
    (Mon–Fri), ``weekend`` (Sat/Sun), ``holiday`` (a date in ``holidays``) or
    ``any``. ``people_needed`` is how many auto-fill puts on one day. Who may
    take the type is in ``ShiftTypeRule``. Seeded by ``crud/call.seed_shift_types``.
    """

    __tablename__ = "shift_types"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    key = Column(String(50), nullable=False, unique=True)
    name = Column(Text, nullable=False, unique=True)
    weight = Column(Float, nullable=False)
    color = Column(String(7), nullable=True)  # hex color like #FF5722
    days = Column(String(10), nullable=False, default="any")
    active = Column(Boolean, nullable=False, default=True)
    people_needed = Column(Integer, nullable=False, default=1, server_default=text("1"))
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "days IN ('weekday', 'weekend', 'holiday', 'any')",
            name="check_shift_type_days",
        ),
    )


class ShiftTypeRule(Base):
    """Who may take a shift type, from ``starts_on`` (empty: from the
    beginning) until the type's next rule starts. No rule: everybody.

    ``levels`` and ``group_ids`` are JSON lists; see ``services/call_pools.py``.
    Old rules stay, because shifts are judged by the rule of their own date.
    """

    __tablename__ = "shift_type_rules"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    shift_type_id = Column(String(36), ForeignKey("shift_types.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    starts_on = Column(Date, nullable=True)
    levels = Column(Text, nullable=False, default="[]")
    group_ids = Column(Text, nullable=False, default="[]")


class TraineeGroup(Base):
    """A named group of trainees: interns, seniors, a service team.

    Everybody at one of ``levels`` (a JSON list) belongs to it, and moves on by
    themselves when their level goes up; ``members`` are added by hand.
    """

    __tablename__ = "trainee_groups"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(Text, nullable=False, unique=True)
    color = Column(String(7), nullable=True)
    levels = Column(Text, nullable=False, default="[]")
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    members = relationship("TraineeGroupMember", cascade="all, delete-orphan",
                           order_by="TraineeGroupMember.start_date", lazy="selectin")


class TraineeGroupMember(Base):
    """One person in a group, for good or between two dates (both included)."""

    __tablename__ = "trainee_group_members"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    group_id = Column(String(36), ForeignKey("trainee_groups.id", ondelete="CASCADE"),
                      nullable=False, index=True)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"),
                       nullable=False, index=True)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)


class CallShift(Base):
    """One fellow on one shift on one date.

    A fellow may hold several shift types on the same date (e.g. weekend
    rounds plus a weeknight); the unique rule only blocks the exact triple.

    ``credit_fellow_id`` is set only when the shift was covered or worked as a
    payback: the points count for that fellow instead of the one who works it.
    ``reason`` is written by the system when auto-fill is applied. It states
    facts about this fellow on this shift, so it is cleared when either changes.
    ``reason_from`` and ``reason_to`` are the first and last day of the shifts it
    counted; ``services/drafts.py`` needs them.
    ``autofill_run_id`` tags the shifts one auto-fill apply created, so the
    chief can list runs and undo one.
    """

    __tablename__ = "call_shifts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    date = Column(Date, nullable=False, index=True)
    shift_type_id = Column(String(36), ForeignKey("shift_types.id", ondelete="CASCADE"), nullable=False)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    credit_fellow_id = Column(
        String(36), ForeignKey("fellows.id", ondelete="SET NULL"), nullable=True)
    autofill_run_id = Column(
        String(36), ForeignKey("autofill_runs.id", ondelete="SET NULL"),
        nullable=True, index=True)
    note = Column(Text, nullable=True)
    reason = Column(Text, nullable=True)
    reason_from = Column(Date, nullable=True)
    reason_to = Column(Date, nullable=True)
    # Raised on every update. Two requests that read the same row cannot both
    # write it: the second gets a 409 instead of a second debt.
    version = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("date", "shift_type_id", "fellow_id", name="uq_call_shift_triple"),
    )
    __mapper_args__ = {"version_id_col": version}

    credit_fellow = relationship("Fellow", foreign_keys=[credit_fellow_id], lazy="selectin")

    @validates("date", "shift_type_id", "fellow_id")
    def _reason_belongs_to_the_old_shift(self, key, value):
        """Here rather than in each writer: no path can forget it."""
        old = getattr(self, key)
        if old is not None and old != value:
            self.reason = None
        return value


class CallMonth(Base):
    """Whether a month of call is published. No row means it is.

    ``services/drafts.py`` keeps everything dated in a draft month from everyone
    but the chief.
    """

    __tablename__ = "call_months"

    year = Column(Integer, primary_key=True, autoincrement=False)
    month = Column(Integer, primary_key=True, autoincrement=False)
    status = Column(String(20), nullable=False)

    __table_args__ = (
        CheckConstraint("month BETWEEN 1 AND 12", name="check_call_month_month"),
        CheckConstraint("status IN ('draft', 'published')", name="check_call_month_status"),
    )


class AutofillRun(Base):
    """One apply of auto-fill (spec: phase B.8).

    Records the range, the count and when it ran. ``shifts_json`` is the
    snapshot undo works from: ``[{shift_id, fellow_id, date, shift_type_id}]``
    as written, so a shift whose fellow, date or type changed since can be
    told from one that is untouched. ``undone_at`` marks a run already undone,
    so undoing twice is refused instead of silently repeating.
    """

    __tablename__ = "autofill_runs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    shift_count = Column(Integer, nullable=False)
    shifts_json = Column(Text, nullable=False, default="[]")
    undone_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    version = Column(Integer, nullable=False)  # see CallShift

    __mapper_args__ = {"version_id_col": version}


class BackupWeek(Base):
    """The weekly backup person (spec: phase B.9): one Monday-start week, one fellow.

    Off unless the chief enables it; not counted in call points. ``week_start``
    is always a Monday (the router refuses any other day) and unique, so a week
    has at most one backup.
    """

    __tablename__ = "backup_weeks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    week_start = Column(Date, nullable=False)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("week_start", name="uq_backup_week_week"),
    )

    fellow = relationship("Fellow", lazy="selectin")


class Holiday(Base):
    """A date the program treats as a holiday (drives holiday shifts/tally)."""

    __tablename__ = "holidays"

    date = Column(Date, primary_key=True)
    name = Column(Text, nullable=False)


class TimeOff(Base):
    """A fellow's absence from call (spec: phase 5 requests).

    ``status`` starts ``pending``; the chief approves, denies or (by cancelling
    through ``/cancel``) drops it. Approved days make the fellow unavailable
    for autofill and raise a tally warning when a shift lands on them.
    """

    __tablename__ = "time_off"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    kind = Column(String(20), nullable=False, default="other")
    status = Column(String(20), nullable=False, default="pending")
    note = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    decided_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('vacation', 'sick', 'conference', 'interview', 'other')",
            name="check_time_off_kind",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'cancelled')",
            name="check_time_off_status",
        ),
    )


class CallRules(Base):
    """The program's call rules: one row, absent until the chief saves any.

    ``exempt_rotations``: JSON list of ``{name, exempt_weekdays,
    exempt_weekends}``. ``no_call_sessions``: JSON list of AM/PM names.
    """

    __tablename__ = "call_rules"

    id = Column(Integer, primary_key=True, default=1)
    exempt_rotations = Column(Text, nullable=False, default="[]")
    no_call_sessions = Column(Text, nullable=False, default="[]")
    make_up_exempt_call = Column(Boolean, nullable=False, default=False)
    preference_day_cap = Column(Integer, nullable=False, default=20)

    __table_args__ = (CheckConstraint("id = 1", name="check_call_rules_single_row"),)


class RotationAlias(Base):
    """Who a name in the rotation CSV is, when it is not in the people list."""

    __tablename__ = "rotation_aliases"

    name_key = Column(Text, primary_key=True)  # trimmed, lower case
    name = Column(Text, nullable=False)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)


class CallPreference(Base):
    """Dates a fellow would rather not take call. A wish, never a guarantee."""

    __tablename__ = "call_preferences"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)


class Payback(Base):
    """One covered shift that the covered fellow owes back.

    The covered date and type are copied, and the shift links may become NULL,
    so the debt survives deletion of either shift. A debt is repaid with the
    same shift type unless the chief overrides that.
    """

    __tablename__ = "paybacks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    debtor_fellow_id = Column(
        String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    creditor_fellow_id = Column(
        String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    covered_date = Column(Date, nullable=False)
    covered_type_id = Column(
        String(36), ForeignKey("shift_types.id", ondelete="SET NULL"), nullable=True)
    covered_type_key = Column(String(50), nullable=False)
    covered_type_name = Column(Text, nullable=False)
    cover_shift_id = Column(
        String(36), ForeignKey("call_shifts.id", ondelete="SET NULL"), nullable=True)
    repay_shift_id = Column(
        String(36), ForeignKey("call_shifts.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), nullable=False, default="owed")
    reason = Column(String(20), nullable=False, default="other")
    note = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    settled_at = Column(TIMESTAMP(timezone=True), nullable=True)
    version = Column(Integer, nullable=False)  # see CallShift

    repay_shift = relationship("CallShift", foreign_keys=[repay_shift_id], viewonly=True)

    __table_args__ = (
        CheckConstraint("status IN ('owed', 'repaid', 'forgiven')", name="check_payback_status"),
        CheckConstraint("reason IN ('sick', 'emergency', 'other')", name="check_payback_reason"),
        CheckConstraint("debtor_fellow_id != creditor_fellow_id", name="check_payback_two_people"),
    )
    __mapper_args__ = {"version_id_col": version}

    debtor = relationship("Fellow", foreign_keys=[debtor_fellow_id], lazy="selectin")
    creditor = relationship("Fellow", foreign_keys=[creditor_fellow_id], lazy="selectin")
    covered_type = relationship("ShiftType", lazy="selectin")


class SwapRequest(Base):
    """A request to move one call shift to another fellow (spec: phase 5).

    ``from_fellow_id`` is the shift's holder when the request was made, so
    deciding can detect that the shift moved on in the meantime. A give-away
    (spec B.7) is created without ``to_fellow_id``; the chief picks the
    receiver when approving. Approval reassigns the shift in the same
    transaction; only one pending swap may exist per shift, and any path that
    changes or deletes the shift cancels it (``crud.requests.cancel_pending_swaps``).
    """

    __tablename__ = "swap_requests"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    shift_id = Column(String(36), ForeignKey("call_shifts.id", ondelete="CASCADE"), nullable=False)
    from_fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=False)
    to_fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="CASCADE"), nullable=True)
    status = Column(String(20), nullable=False, default="pending")
    note = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    decided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    version = Column(Integer, nullable=False)  # see CallShift

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'cancelled')",
            name="check_swap_request_status",
        ),
        Index("uq_swap_requests_pending", "shift_id", unique=True,
              sqlite_where=text("status = 'pending'"),
              postgresql_where=text("status = 'pending'")),
    )
    __mapper_args__ = {"version_id_col": version}


# Tables of the first version. Their rows were copied into the conference tables
# below and stay as an untouched fallback: the app neither reads nor writes them.
LEGACY_TABLES = frozenset({"presentations", "events"})


class ConferenceSeries(Base):
    """A conference the program runs: journal club, M&M, research meeting, ...

    The rule (``recurrence`` to ``end_date``, see ``services/conference_dates.py``)
    only proposes dates; the sessions are what really happens. ``skipped_dates``
    are rule dates the chief deleted, so they are never proposed again.
    ``generated_through`` is the last day sessions were made for.
    ``eligible_levels`` is a JSON list of training levels; empty means everyone.
    """

    __tablename__ = "conference_series"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(Text, nullable=False, unique=True)
    template = Column(String(30), nullable=False, default="blank")
    color = Column(String(7), nullable=False, default="#475569")
    description = Column(Text, nullable=True)
    start_time = Column(Time, nullable=True)
    location = Column(Text, nullable=True)
    recurrence = Column(String(10), nullable=False, default="none")
    interval_weeks = Column(Integer, nullable=False, default=1)
    weekday = Column(Integer, nullable=True)  # 0 = Monday
    month_week = Column(Integer, nullable=True)  # 1 to 4, or -1 for the last
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    presenters_per_session = Column(Integer, nullable=False, default=1)
    eligible_levels = Column(Text, nullable=False, default="[]")
    trainees_can_edit = Column(Boolean, nullable=False, default=False)  # topic, links, articles
    trainees_can_schedule = Column(Boolean, nullable=False, default=False)  # presenters, dates
    articles_enabled = Column(Boolean, nullable=False, default=False)
    archived = Column(Boolean, nullable=False, default=False)
    skipped_dates = Column(Text, nullable=False, default="[]")
    generated_through = Column(Date, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    version = Column(Integer, nullable=False)  # see CallShift

    __table_args__ = (
        CheckConstraint("recurrence IN ('none', 'weekly', 'monthly')",
                        name="check_conference_recurrence"),
        CheckConstraint("interval_weeks BETWEEN 1 AND 12", name="check_conference_interval"),
        CheckConstraint("recurrence = 'none' OR (start_date IS NOT NULL AND weekday IS NOT NULL)",
                        name="check_conference_rule"),
    )
    __mapper_args__ = {"version_id_col": version}


class ConferenceSession(Base):
    """One date of a conference, or a calendar entry that belongs to none.

    ``kind`` is set only without a series: a deadline, a meeting, anything else.
    ``slot_date`` is the rule date this session stands for. It stays the same
    when the session is moved, so the rule does not fill the gap again; it is
    empty for dates added by hand. ``title`` is the topic.
    """

    __tablename__ = "conference_sessions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    series_id = Column(String(36), ForeignKey("conference_series.id", ondelete="CASCADE"),
                       nullable=True, index=True)
    kind = Column(String(20), nullable=True)
    date = Column(Date, nullable=False, index=True)
    slot_date = Column(Date, nullable=True)
    start_time = Column(Time, nullable=True)
    location = Column(Text, nullable=True)
    title = Column(Text, nullable=True)
    note = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="scheduled")
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), nullable=True)  # empty: never changed
    version = Column(Integer, nullable=False)  # see CallShift

    __table_args__ = (
        UniqueConstraint("series_id", "slot_date", name="uq_conference_session_slot"),
        CheckConstraint("status IN ('scheduled', 'cancelled')", name="check_conference_status"),
        CheckConstraint("kind IN ('meeting', 'deadline', 'other')", name="check_conference_kind"),
        CheckConstraint("(series_id IS NULL) = (kind IS NOT NULL)", name="check_conference_owner"),
    )
    __mapper_args__ = {"version_id_col": version}

    series = relationship("ConferenceSeries", lazy="selectin")
    presenters = relationship("ConferencePresenter", cascade="all, delete-orphan",
                              order_by="ConferencePresenter.position", lazy="selectin")
    links = relationship("ConferenceLink", cascade="all, delete-orphan",
                         order_by="ConferenceLink.position", lazy="selectin")
    article_links = relationship("ConferenceArticle", cascade="all, delete-orphan",
                                 order_by="ConferenceArticle.position", lazy="selectin")

    @property
    def articles(self) -> list[Article]:
        return [link.article for link in self.article_links]


class ConferencePresenter(Base):
    """Who presents, by person id.

    ``name`` is used only when there is no such person: carried over from the
    first version, which stored names, or kept when a person is deleted.
    """

    __tablename__ = "conference_presenters"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = Column(String(36), ForeignKey("conference_sessions.id", ondelete="CASCADE"),
                        nullable=False)
    fellow_id = Column(String(36), ForeignKey("fellows.id", ondelete="SET NULL"),
                       nullable=True, index=True)
    name = Column(Text, nullable=True)
    position = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("session_id", "fellow_id", name="uq_conference_presenter"),
        CheckConstraint("fellow_id IS NOT NULL OR name IS NOT NULL",
                        name="check_conference_presenter_known"),
    )

    fellow = relationship("Fellow", lazy="selectin")

    @property
    def display_name(self) -> str:
        return self.fellow.name if self.fellow else self.name


class ConferenceLink(Base):
    """Material for a session: a link to approved storage, never a file."""

    __tablename__ = "conference_links"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = Column(String(36), ForeignKey("conference_sessions.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    title = Column(Text, nullable=False)
    url = Column(Text, nullable=False)
    position = Column(Integer, nullable=False, default=0)


class ConferenceArticle(Base):
    """A library article discussed at a session."""

    __tablename__ = "conference_session_articles"

    session_id = Column(String(36), ForeignKey("conference_sessions.id", ondelete="CASCADE"),
                        primary_key=True)
    article_id = Column(String(36), ForeignKey("articles.id", ondelete="CASCADE"),
                        primary_key=True, index=True)
    position = Column(Integer, nullable=False, default=0)

    article = relationship("Article", lazy="selectin")


class ConferencePush(Base):
    """One "push back": what moved where, so that it can be undone."""

    __tablename__ = "conference_pushes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    series_id = Column(String(36), ForeignKey("conference_series.id", ondelete="CASCADE"),
                       nullable=False, index=True)
    from_date = Column(Date, nullable=False)
    new_date = Column(Date, nullable=True)  # empty: the session was cancelled
    moved_count = Column(Integer, nullable=False)
    snapshot_json = Column(Text, nullable=False)
    undone_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
    version = Column(Integer, nullable=False)  # see CallShift

    __mapper_args__ = {"version_id_col": version}


class Announcement(Base):
    """A program announcement (spec: phase 5).

    ``pinned`` announcements sort first on the dashboard; ``expires_on``
    (inclusive) drops the announcement from active views after that date.
    """

    __tablename__ = "announcements"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False)
    pinned = Column(Boolean, nullable=False, default=False)
    expires_on = Column(Date, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)


class Resource(Base):
    """A linked reference (spec: phase 5): title, URL and category."""

    __tablename__ = "resources"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(Text, nullable=False)
    url = Column(Text, nullable=False)
    category = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)


class DocumentFolder(Base):
    """A folder of the Documents page. ``parent_id`` empty: at the top.

    Names are unique among their neighbours, whatever the case. The app checks
    that (crud/documents.py): SQLite would let two NULL parents differ.
    """

    __tablename__ = "document_folders"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(Text, nullable=False)
    parent_id = Column(
        String(36), ForeignKey("document_folders.id", ondelete="CASCADE"), nullable=True, index=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)


class DocumentFile(Base):
    """A file of the Documents page. Not ``Document``: that is search text.

    The content is in ``documents_dir()/stored_name``, or in ``....held`` while
    ``status`` is ``held``: the check found something and the chief has not
    decided. ``check_status`` is clear, partial, unchecked or flagged;
    ``check_detail`` is JSON with the rule ids and the reasons. A flagged file
    that is ``ready`` was uploaded anyway. ``uploader_name`` is only known for
    somebody with an own login, and stays when that person is deleted.
    """

    __tablename__ = "document_files"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    folder_id = Column(
        String(36), ForeignKey("document_folders.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(Text, nullable=False)
    stored_name = Column(String(32), nullable=False, unique=True)
    size_bytes = Column(Integer, nullable=False)
    is_pdf = Column(Boolean, nullable=False, default=False)
    status = Column(String(10), nullable=False)
    check_status = Column(String(10), nullable=False)
    check_detail = Column(Text, nullable=False)
    uploader_role = Column(String(10), nullable=False, default="chief", server_default="chief")
    uploader_name = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('held', 'ready')", name="check_document_file_status"),
        CheckConstraint(
            "check_status IN ('clear', 'partial', 'unchecked', 'flagged')",
            name="check_document_file_check",
        ),
    )


class FeedToken(Base):
    """The public calendar-feed credential (spec: phase 5).

    Only the SHA-256 of the token is stored, so a database leak cannot be
    replayed against the feed. At most one row exists; regenerating replaces
    it and ``DELETE`` removes it.
    """

    __tablename__ = "feed_tokens"

    token_hash = Column(String(64), primary_key=True)
    created_at = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)
