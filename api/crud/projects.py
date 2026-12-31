from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Project, ProjectContributor, Task


def _field(item, key, default=None):
    """Read ``key`` from a dict or a pydantic model interchangeably."""
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def create_project(
    db: Session,
    *,
    title: str,
    description=None,
    project_type: str = "other",
    stage: str = "idea",
    target_date=None,
    irb_status=None,
    irb_reference=None,
    irb_expiry=None,
    fellow_ids=None,
    tasks=None,
) -> Project:
    """Insert a project with its contributors and tasks in one commit.

    ``fellow_ids`` are validated by the router (404 if unknown). ``tasks``
    is a list of dicts with ``title``, ``status``, ``due_date``.
    """
    from services.audit import _serialize, record_change

    project = Project(
        title=title,
        description=description,
        project_type=project_type,
        stage=stage,
        target_date=target_date,
        irb_status=irb_status,
        irb_reference=irb_reference,
        irb_expiry=irb_expiry,
    )
    db.add(project)
    db.flush()

    for fid in dict.fromkeys(fellow_ids or []):
        db.add(ProjectContributor(project_id=project.id, fellow_id=fid))

    created_tasks = []
    for i, task in enumerate(tasks or []):
        t = Task(
            project_id=project.id,
            title=_field(task, "title"),
            status=_field(task, "status", "todo") or "todo",
            due_date=_field(task, "due_date"),
            sort_order=i,
        )
        created_tasks.append(t)
        db.add(t)

    db.commit()
    db.refresh(project)
    record_change(db, "project", "create", after=_serialize(project))
    for t in created_tasks:
        record_change(db, "task", "create", entity_id=project.id, after=_serialize(t))
    return project


def list_projects(
    db: Session,
    project_type: str | None = None,
    stage: str | None = None,
    contributor_id: str | None = None,
    search: str | None = None,
):
    """Return projects as a list of ORM objects (contributors+tasks eager-loaded).

    Each result is a ``Project``; the router serializes task progress.
    """
    query = db.query(Project)
    if project_type:
        query = query.filter(Project.project_type == project_type)
    if stage:
        query = query.filter(Project.stage == stage)
    if contributor_id:
        query = query.filter(
            Project.id.in_(
                db.query(ProjectContributor.project_id).filter(
                    ProjectContributor.fellow_id == contributor_id
                )
            )
        )
    if search:
        like = f"%{search}%"
        query = query.filter(
            (Project.title.ilike(like)) | (Project.description.ilike(like))
        )
    return query.order_by(Project.created_at.desc(), Project.title).all()


def get_project(db: Session, project_id: str) -> Project | None:
    return db.query(Project).filter(Project.id == project_id).first()


def project_progress(project: Project) -> tuple[int, int]:
    """Return ``(task_done, task_total)`` for a project (tasks eager-loaded)."""
    total = len(project.tasks)
    done = sum(1 for t in project.tasks if t.status == "done")
    return done, total


UPDATABLE_PROJECT_FIELDS = frozenset(
    {
        "title",
        "description",
        "project_type",
        "stage",
        "target_date",
        "irb_status",
        "irb_reference",
        "irb_expiry",
    }
)


def update_project(db: Session, project: Project, **changes) -> Project:
    """Apply the provided fields to a project and commit.

    ``changes`` holds only the fields the caller explicitly set (typically
    ``request.model_dump(exclude_unset=True)``). A value of ``None`` clears
    that column to NULL; omitting a key leaves it untouched.
    """
    from services.audit import _serialize, record_change

    before = _serialize(project)
    for key, value in changes.items():
        if key in UPDATABLE_PROJECT_FIELDS:
            setattr(project, key, value)
    db.commit()
    db.refresh(project)
    record_change(db, "project", "update", entity_id=project.id, before=before, after=_serialize(project))
    return project


def set_contributors(db: Session, project: Project, fellow_ids) -> Project:
    """Replace the set of contributors on a project (validated by caller)."""
    from services.audit import record_change

    before = {"fellow_ids": [str(c.fellow_id) for c in project.contributors]}
    after = {"fellow_ids": [str(fid) for fid in fellow_ids]}
    existing = {c.fellow_id: c for c in project.contributors}
    keep = set(fellow_ids)
    for fid, contrib in existing.items():
        if fid not in keep:
            db.delete(contrib)
    for fid in keep:
        if fid not in existing:
            db.add(ProjectContributor(project_id=project.id, fellow_id=fid))
    db.commit()
    db.refresh(project)
    record_change(db, "project", "update", entity_id=project.id, before=before, after=after)
    return project


def delete_project(db: Session, project: Project) -> None:
    from services.audit import _serialize, record_change

    # Fellows may delete projects, so the log must hold enough to undo it.
    before = {
        **_serialize(project),
        "fellow_ids": [str(c.fellow_id) for c in project.contributors],
        "tasks": [_serialize(t) for t in project.tasks],
    }
    db.delete(project)
    db.commit()
    record_change(db, "project", "delete", entity_id=project.id, before=before)


def move_stage(db: Session, project: Project, stage: str) -> Project:
    from services.audit import record_change

    previous_stage = project.stage
    project.stage = stage
    db.commit()
    db.refresh(project)
    record_change(
        db,
        "project",
        "update",
        entity_id=project.id,
        before={"stage": previous_stage},
        after={"stage": stage},
    )
    return project


# ── Task helpers ──────────────────────────────────────
def get_task(db: Session, task_id: str) -> Task | None:
    return db.query(Task).filter(Task.id == task_id).first()


def get_project_task(db: Session, project: Project, task_id: str) -> Task | None:
    return (
        db.query(Task)
        .filter(Task.id == task_id, Task.project_id == project.id)
        .first()
    )


def add_task(
    db: Session,
    project: Project,
    *,
    title: str,
    status: str = "todo",
    due_date=None,
) -> Task:
    # Append after the current max sort_order so the card appears last.
    from services.audit import _serialize, record_change

    rows = db.query(func.max(Task.sort_order)).filter(Task.project_id == project.id).all()
    next_order = (rows[0][0] if rows and rows[0][0] is not None else -1) + 1
    task = Task(
        project_id=project.id,
        title=title,
        status=status,
        due_date=due_date,
        sort_order=next_order,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    record_change(db, "task", "create", entity_id=project.id, after=_serialize(task))
    return task


def update_task(db: Session, task: Task, **changes) -> Task:
    """Apply the provided fields (explicit ``None`` clears the column)."""
    from services.audit import _serialize, record_change

    before = _serialize(task)
    for key, value in changes.items():
        if key in {"title", "status", "due_date"}:
            setattr(task, key, value)
    db.commit()
    db.refresh(task)
    record_change(db, "task", "update", entity_id=task.project_id, before=before, after=_serialize(task))
    return task


def delete_task(db: Session, task: Task) -> None:
    from services.audit import _serialize, record_change

    before = _serialize(task)
    db.delete(task)
    db.commit()
    record_change(db, "task", "delete", entity_id=task.project_id, before=before)


def reorder_tasks(db: Session, project: Project, task_ids) -> None:
    """Persist a new ordering given by ``task_ids`` (project-scoped).

    Tasks not present in ``task_ids`` are appended in their current order.
    """
    from services.audit import record_change

    before = [
        {"id": str(t.id), "sort_order": t.sort_order}
        for t in sorted(project.tasks, key=lambda t: (t.sort_order, t.id))
    ]
    present = set(task_ids)
    position = {tid: i for i, tid in enumerate(task_ids)}
    remaining = [t for t in project.tasks if t.id not in present]
    offset = len(task_ids)
    for task in project.tasks:
        if task.id in present:
            task.sort_order = position[task.id]
        else:
            task.sort_order = offset + remaining.index(task)
    db.commit()
    after = [
        {"id": str(t.id), "sort_order": t.sort_order}
        for t in sorted(project.tasks, key=lambda t: (t.sort_order, t.id))
    ]
    record_change(db, "task", "update", entity_id=project.id, before=before, after=after)