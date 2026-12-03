from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_editor
from app.core.audit import diff, log_action, resolve_names, snapshot
from app.core.database import get_db
from app.models import GalleryCategory, GalleryPhoto, User
from app.schemas import (
    GalleryCategoryBase,
    GalleryCategoryResponse,
    GalleryPhotoBase,
    GalleryPhotoResponse,
    GalleryPhotoUpdate,
)

router = APIRouter()

PHOTO_FIELDS = ["image_url", "title", "description", "category_id"]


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
@router.get("/photos", response_model=List[GalleryPhotoResponse])
def list_photos(db: Session = Depends(get_db)):
    return (
        db.query(GalleryPhoto)
        .options(selectinload(GalleryPhoto.category))
        .order_by(GalleryPhoto.created_at.desc())
        .all()
    )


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
    log_action(db, admin, "create", "gallery_photo", photo.id, photo.title, commit=False)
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
    log_action(db, admin, "update", "gallery_photo", photo.id, photo.title,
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
    log_action(db, admin, "delete", "gallery_photo", photo.id, photo.title, commit=False)
    db.delete(photo)
    db.commit()
    return {"detail": "Photo supprimée"}
