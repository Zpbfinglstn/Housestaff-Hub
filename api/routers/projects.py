from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import fellows as crud_fellows
from crud import projects as crud_projects
from database import get_db
from models import Project
from services.phi_guard import IdentifierText
from schemas import (
    ProjectContributorsRequest,
    ProjectCreateRequest,
    ProjectDetailResponse,
    ProjectListResponse,
    ProjectMoveRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    TaskCreateRequest,
    TaskOrderRequest,
    TaskResponse,
    TaskUpdateRequest,
)

router = APIRouter()


# ── Serialization ─────────────────────────────────────
def _task_response(task) -> TaskResponse:
    return TaskResponse(
        id=str(task.id),
        title=task.title,
        status=task.status,
        due_date=task.due_date,
        sort_order=task.sort_order,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _project_response(project: Project) -> ProjectResponse:
    task_done, task_total = crud_projects.project_progress(project)
    contributors = [
        {
            "fellow_id": str(c.fellow_id),
            "name": c.fellow.name,
            "role": c.fellow.role,
        }
        for c in sorted(project.contributors, key=lambda c: (c.fellow.role, c.fellow.name))
    ]
    return ProjectResponse(
        id=str(project.id),
        title=project.title,
        description=project.description,
        project_type=project.project_type,
        stage=project.stage,
        target_date=project.target_date,
        irb_status=project.irb_status,
        irb_reference=project.irb_reference,
        irb_expiry=project.irb_expiry,
        created_at=project.created_at,
        updated_at=project.updated_at,
        contributors=contributors,
        task_total=task_total,
        task_done=task_done,
    )


def _detail_response(project: Project) -> ProjectDetailResponse:
    base = _project_response(project)
    tasks = [
        _task_response(t)
        for t in sorted(project.tasks, key=lambda t: (t.sort_order, t.created_at, t.id))
    ]
    return ProjectDetailResponse(**base.model_dump(), tasks=tasks)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = crud_projects.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _validate_fellow_ids(db: Session, fellow_ids) -> None:
    for fid in fellow_ids:
        if not crud_fellows.get_fellow_by_id(db, fid):
            raise HTTPException(
                status_code=404, detail=f"Person with id '{fid}' not found"
            )


# ── Project endpoints ─────────────────────────────────
@router.get("", response_model=ProjectListResponse)
def list_projects(
    project_type: str | None = None,
    stage: str | None = None,
    contributor_id: str | None = None,
    search: IdentifierText | None = None,
    db: Session = Depends(get_db),
):
    projects = crud_projects.list_projects(
        db,
        project_type=project_type,
        stage=stage,
        contributor_id=contributor_id,
        search=search,
    )
    return ProjectListResponse(
        total=len(projects),
        projects=[_project_response(p) for p in projects],
    )


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(request: ProjectCreateRequest, db: Session = Depends(get_db)):
    _validate_fellow_ids(db, request.fellow_ids)
    project = crud_projects.create_project(
        db,
        title=request.title,
        description=request.description,
        project_type=request.project_type,
        stage=request.stage,
        target_date=request.target_date,
        irb_status=request.irb_status,
        irb_reference=request.irb_reference,
        irb_expiry=request.irb_expiry,
        fellow_ids=request.fellow_ids,
        tasks=[t.model_dump() for t in request.tasks],
    )
    return _project_response(project)


@router.get("/{project_id}", response_model=ProjectDetailResponse)
def get_project(project_id: str, db: Session = Depends(get_db)):
    project = _get_project_or_404(db, project_id)
    return _detail_response(project)


@router.put("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str, request: ProjectUpdateRequest, db: Session = Depends(get_db)
):
    project = _get_project_or_404(db, project_id)
    # Only fields the caller actually sent are applied; unset fields keep
    # their current value (an explicit ``null`` clears the column).
    project = crud_projects.update_project(db, project, **request.model_dump(exclude_unset=True))
    return _project_response(project)


@router.delete("/{project_id}")
def delete_project(project_id: str, db: Session = Depends(get_db)):
    project = _get_project_or_404(db, project_id)
    crud_projects.delete_project(db, project)
    return {"message": "Project deleted"}


@router.put("/{project_id}/contributors", response_model=ProjectResponse)
def set_contributors(
    project_id: str, request: ProjectContributorsRequest, db: Session = Depends(get_db)
):
    project = _get_project_or_404(db, project_id)
    _validate_fellow_ids(db, request.fellow_ids)
    project = crud_projects.set_contributors(db, project, request.fellow_ids)
    return _project_response(project)


@router.post("/{project_id}/move", response_model=ProjectResponse)
def move_project(
    project_id: str, request: ProjectMoveRequest, db: Session = Depends(get_db)
):
    project = _get_project_or_404(db, project_id)
    project = crud_projects.move_stage(db, project, request.stage)
    return _project_response(project)


# ── Task endpoints ────────────────────────────────────
@router.get("/{project_id}/tasks", response_model=list[TaskResponse])
def list_tasks(project_id: str, db: Session = Depends(get_db)):
    project = _get_project_or_404(db, project_id)
    return [
        _task_response(t)
        for t in sorted(project.tasks, key=lambda t: (t.sort_order, t.created_at, t.id))
    ]


@router.post("/{project_id}/tasks", response_model=TaskResponse, status_code=201)
def create_task(
    project_id: str, request: TaskCreateRequest, db: Session = Depends(get_db)
):
    project = _get_project_or_404(db, project_id)
    task = crud_projects.add_task(
        db,
        project,
        title=request.title,
        status=request.status or "todo",
        due_date=request.due_date,
    )
    return _task_response(task)


def _get_task_or_404(db: Session, project_id: str, task_id: str):
    project = _get_project_or_404(db, project_id)
    task = crud_projects.get_project_task(db, project, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


# NOTE: registered before the ``/{task_id}`` routes so the literal path
# ``.../tasks/order`` matches this handler instead of ``task_id="order"``.
@router.put("/{project_id}/tasks/order", response_model=list[TaskResponse])
def reorder_tasks(
    project_id: str, request: TaskOrderRequest, db: Session = Depends(get_db)
):
    project = _get_project_or_404(db, project_id)
    known = {t.id for t in project.tasks}
    if not set(request.task_ids) <= known:
        raise HTTPException(status_code=404, detail="Unknown task id in ordering")
    crud_projects.reorder_tasks(db, project, request.task_ids)
    return [
        _task_response(t)
        for t in sorted(project.tasks, key=lambda t: (t.sort_order, t.created_at, t.id))
    ]


@router.put("/{project_id}/tasks/{task_id}", response_model=TaskResponse)
def update_task(
    project_id: str,
    task_id: str,
    request: TaskUpdateRequest,
    db: Session = Depends(get_db),
):
    task = _get_task_or_404(db, project_id, task_id)
    task = crud_projects.update_task(db, task, **request.model_dump(exclude_unset=True))
    return _task_response(task)


@router.delete("/{project_id}/tasks/{task_id}")
def delete_task(project_id: str, task_id: str, db: Session = Depends(get_db)):
    task = _get_task_or_404(db, project_id, task_id)
    crud_projects.delete_task(db, task)
    return {"message": "Task deleted"}