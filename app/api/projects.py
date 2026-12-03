from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_editor
from app.core.audit import diff, log_action, snapshot
from app.core.database import get_db
from app.models import Project, ProjectImage, User
from app.schemas import ProjectCreate, ProjectResponse, ProjectUpdate

router = APIRouter()

TRACKED_FIELDS = ["name", "client_name", "location", "description", "is_published"]


def _get_or_404(db: Session, project_id: int) -> Project:
    project = (
        db.query(Project)
        .options(selectinload(Project.images))
        .filter(Project.id == project_id)
        .first()
    )
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Projet non trouvé")
    return project


# ── Public ────────────────────────────────────────────────
@router.get("/", response_model=List[ProjectResponse])
def list_projects(
    limit: int | None = Query(None, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Project)
        .options(selectinload(Project.images))
        .filter(Project.is_published == True)  # noqa: E712
        .order_by(Project.created_at.desc())
    )
    if limit:
        query = query.limit(limit)
    return query.all()


@router.get("/all-admin", response_model=List[ProjectResponse])
def list_projects_admin(
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    return (
        db.query(Project)
        .options(selectinload(Project.images))
        .order_by(Project.created_at.desc())
        .all()
    )


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, db: Session = Depends(get_db)):
    project = _get_or_404(db, project_id)
    if not project.is_published:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Projet non trouvé")
    return project


# ── Admin ─────────────────────────────────────────────────
@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    request: ProjectCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    project = Project(**request.model_dump(exclude={"images"}))
    project.images = [
        ProjectImage(image_url=img.image_url, caption=img.caption, position=i)
        for i, img in enumerate(request.images)
    ]
    db.add(project)
    db.flush()
    log_action(
        db, admin, "create", "project", project.id, project.name,
        {"images": [None, f"{len(project.images)} photo(s)"]}, commit=False,
    )
    db.commit()
    return _get_or_404(db, project.id)


@router.put("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: int,
    request: ProjectUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    project = _get_or_404(db, project_id)
    before = snapshot(project, TRACKED_FIELDS)
    before_urls = [img.image_url for img in project.images]

    for key, value in request.model_dump(exclude_unset=True, exclude={"images"}).items():
        setattr(project, key, value)

    if request.images is not None:
        project.images.clear()
        db.flush()
        project.images.extend(
            ProjectImage(image_url=img.image_url, caption=img.caption, position=i)
            for i, img in enumerate(request.images)
        )

    changes = diff(before, snapshot(project, TRACKED_FIELDS))
    if request.images is not None:
        after_urls = [img.image_url for img in request.images]
        if after_urls != before_urls:
            changes["images"] = [f"{len(before_urls)} photo(s)", f"{len(after_urls)} photo(s)"]

    log_action(db, admin, "update", "project", project.id, project.name, changes, commit=False)
    db.commit()
    return _get_or_404(db, project.id)


@router.delete("/{project_id}")
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    project = _get_or_404(db, project_id)
    log_action(db, admin, "delete", "project", project.id, project.name, commit=False)
    db.delete(project)
    db.commit()
    return {"detail": "Projet supprimé avec succès"}
