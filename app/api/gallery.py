from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_editor
from app.core.audit import diff, log_action, resolve_names, snapshot
from app.core.database import get_db
from app.models import GalleryCategory, GalleryPhoto, Project, User
from app.schemas import (
    GalleryCategoryBase,
    GalleryCategoryResponse,
    GalleryFeed,
    PaginatedGalleryPhotos,
    GalleryPhotoBase,
    GalleryPhotoResponse,
    GalleryPhotoUpdate,
)

router = APIRouter()

PHOTO_FIELDS = ["image_url", "title", "description", "category_id"]


def _label(photo: GalleryPhoto) -> str:
    return photo.title or f"Photo #{photo.id}"


def _pages(total: int, size: int) -> int:
    return max(1, (total + size - 1) // size)


def _check_category(db: Session, category_id: int | None) -> None:
    if category_id and not db.query(GalleryCategory).filter(GalleryCategory.id == category_id).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Catégorie introuvable")


def _photo_or_404(db: Session, photo_id: int) -> GalleryPhoto:
    photo = (
        db.query(GalleryPhoto)
        .options(selectinload(GalleryPhoto.category))
        .filter(GalleryPhoto.id == photo_id)
        .first()
    )
    if not photo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo non trouvée")
    return photo


# ── Catégories ────────────────────────────────────────────
def _photo_counts(db: Session) -> dict[int, int]:
    rows = (
        db.query(GalleryPhoto.category_id, func.count(GalleryPhoto.id))
        .filter(GalleryPhoto.category_id.isnot(None))
        .group_by(GalleryPhoto.category_id)
        .all()
    )
    return {cid: n for cid, n in rows}


def _with_counts(db: Session, categories: list[GalleryCategory]) -> list[dict]:
    counts = _photo_counts(db)
    return [{"id": c.id, "name": c.name, "photo_count": counts.get(c.id, 0)} for c in categories]


@router.get("/categories", response_model=List[GalleryCategoryResponse])
def list_categories(db: Session = Depends(get_db)):
    return _with_counts(db, db.query(GalleryCategory).order_by(GalleryCategory.name.asc()).all())


@router.post("/categories", response_model=GalleryCategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    request: GalleryCategoryBase,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    name = request.name.strip()
    if db.query(GalleryCategory).filter(GalleryCategory.name == name).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cette catégorie existe déjà")
    category = GalleryCategory(name=name)
    db.add(category)
    db.flush()
    log_action(db, admin, "create", "gallery_category", category.id, category.name, commit=False)
    db.commit()
    db.refresh(category)
    return {"id": category.id, "name": category.name, "photo_count": _photo_counts(db).get(category.id, 0)}


@router.put("/categories/{category_id}", response_model=GalleryCategoryResponse)
def update_category(
    category_id: int,
    request: GalleryCategoryBase,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    category = db.query(GalleryCategory).filter(GalleryCategory.id == category_id).first()
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Catégorie non trouvée")
    name = request.name.strip()
    if name != category.name and db.query(GalleryCategory).filter(GalleryCategory.name == name).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cette catégorie existe déjà")
    before = snapshot(category, ["name"])
    category.name = name
    log_action(db, admin, "update", "gallery_category", category.id, category.name,
               diff(before, snapshot(category, ["name"])), commit=False)
    db.commit()
    db.refresh(category)
    return {"id": category.id, "name": category.name, "photo_count": _photo_counts(db).get(category.id, 0)}


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    category = db.query(GalleryCategory).filter(GalleryCategory.id == category_id).first()
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Catégorie non trouvée")
    used = db.query(func.count(GalleryPhoto.id)).filter(GalleryPhoto.category_id == category.id).scalar()
    if used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Impossible de supprimer « {category.name} » : {used} photo(s) l'utilisent encore.",
        )
    log_action(db, admin, "delete", "gallery_category", category.id, category.name, commit=False)
    db.delete(category)
    db.commit()
    return {"detail": "Catégorie supprimée"}


# ── Photos ────────────────────────────────────────────────
@router.get("/photos", response_model=PaginatedGalleryPhotos)
def list_photos(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=50),
    category_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """Photos libres paginées (10 par page). Le filtre porte sur toute la base."""
    query = db.query(GalleryPhoto)
    if category_id:
        query = query.filter(GalleryPhoto.category_id == category_id)
    total = query.count()
    items = (
        query.options(selectinload(GalleryPhoto.category))
        .order_by(GalleryPhoto.created_at.desc(), GalleryPhoto.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    return {"items": items, "total": total, "page": page, "size": size, "pages": _pages(total, size)}


@router.get("/feed", response_model=GalleryFeed)
def gallery_feed(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=50),
    category: Optional[str] = Query(None, description="id de catégorie, « projets » ou vide pour tout"),
    db: Session = Depends(get_db),
):
    """Galerie publique : photos libres + photos des projets publiés, paginées et filtrables."""
    photos = (
        db.query(GalleryPhoto)
        .options(selectinload(GalleryPhoto.category))
        .order_by(GalleryPhoto.created_at.desc(), GalleryPhoto.id.desc())
        .all()
    )
    projects = (
        db.query(Project)
        .options(selectinload(Project.images))
        .filter(Project.is_published.is_(True))
        .order_by(Project.created_at.desc(), Project.id.desc())
        .all()
    )

    entries = []  # (date, item, filtre)
    for p in photos:
        entries.append((p.created_at, {
            "key": f"photo-{p.id}",
            "image_url": p.image_url,
            "title": p.title,
            "description": p.description,
            "category": p.category.name if p.category else "Divers",
            "project": None,
        }, str(p.category_id) if p.category_id else "divers"))
    for pr in projects:
        for img in pr.images:
            entries.append((pr.created_at, {
                "key": f"projet-{pr.id}-{img.id}",
                "image_url": img.image_url,
                "title": img.caption or pr.name,
                "description": f"Client : {pr.client_name}" if pr.client_name else None,
                "category": "Projets",
                "project": {"id": pr.id, "name": pr.name},
            }, "projets"))
    # Tri stable : le plus récent d'abord, l'ordre des images d'un projet est conservé
    entries.sort(key=lambda e: e[0], reverse=True)

    counts: dict[str, int] = {}
    for _, _, f in entries:
        counts[f] = counts.get(f, 0) + 1
    filters = [{"value": "", "label": "Toutes les photos", "count": len(entries)}]
    for c in db.query(GalleryCategory).order_by(GalleryCategory.name.asc()).all():
        if counts.get(str(c.id)):
            filters.append({"value": str(c.id), "label": c.name, "count": counts[str(c.id)]})
    if counts.get("divers"):
        filters.append({"value": "divers", "label": "Divers", "count": counts["divers"]})
    if counts.get("projets"):
        filters.append({"value": "projets", "label": "Projets", "count": counts["projets"]})

    selected = [item for _, item, f in entries if not category or f == category]
    total = len(selected)
    start = (page - 1) * size
    return {
        "items": selected[start:start + size],
        "total": total,
        "page": page,
        "size": size,
        "pages": _pages(total, size),
        "filters": filters,
    }


@router.post("/photos", response_model=GalleryPhotoResponse, status_code=status.HTTP_201_CREATED)
def create_photo(
    request: GalleryPhotoBase,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    _check_category(db, request.category_id)
    photo = GalleryPhoto(**request.model_dump())
    db.add(photo)
    db.flush()
    log_action(db, admin, "create", "gallery_photo", photo.id, _label(photo), commit=False)
    db.commit()
    return _photo_or_404(db, photo.id)


@router.put("/photos/{photo_id}", response_model=GalleryPhotoResponse)
def update_photo(
    photo_id: int,
    request: GalleryPhotoUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    photo = _photo_or_404(db, photo_id)
    data = request.model_dump(exclude_unset=True)
    if "category_id" in data:
        if data["category_id"] == 0:
            data["category_id"] = None
        _check_category(db, data["category_id"])
    before = snapshot(photo, PHOTO_FIELDS)
    for key, value in data.items():
        setattr(photo, key, value)
    log_action(db, admin, "update", "gallery_photo", photo.id, _label(photo),
               resolve_names(db, diff(before, snapshot(photo, PHOTO_FIELDS)), "category_id", GalleryCategory),
               commit=False)
    db.commit()
    return _photo_or_404(db, photo.id)


@router.delete("/photos/{photo_id}")
def delete_photo(
    photo_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    photo = _photo_or_404(db, photo_id)
    log_action(db, admin, "delete", "gallery_photo", photo.id, _label(photo), commit=False)
    db.delete(photo)
    db.commit()
    return {"detail": "Photo supprimée"}
