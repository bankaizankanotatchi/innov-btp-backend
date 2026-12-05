import unicodedata
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_editor
from app.core.audit import diff, log_action, snapshot
from app.core.database import get_db
from app.models import Category, Product, Subcategory, User
from app.schemas import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    SubcategoryBase,
    SubcategoryResponse,
)

router = APIRouter()


def _counts(db: Session) -> tuple[dict[int, int], dict[int, int]]:
    """Nombre de produits par catégorie et par sous-catégorie."""
    by_cat = dict(
        db.query(Product.category_id, func.count(Product.id))
        .filter(Product.category_id.isnot(None))
        .group_by(Product.category_id)
        .all()
    )
    by_sub = dict(
        db.query(Product.subcategory_id, func.count(Product.id))
        .filter(Product.subcategory_id.isnot(None))
        .group_by(Product.subcategory_id)
        .all()
    )
    return by_cat, by_sub


def _sort_key(name: str) -> str:
    """Tri alphabétique sans tenir compte des accents (« Électricité » avec les E)."""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()


def _serialize(category: Category, by_cat: dict[int, int], by_sub: dict[int, int]) -> dict:
    return {
        "id": category.id,
        "name": category.name,
        "description": category.description,
        "product_count": by_cat.get(category.id, 0),
        "subcategories": [
            {"id": s.id, "name": s.name, "category_id": s.category_id, "product_count": by_sub.get(s.id, 0)}
            for s in sorted(category.subcategories, key=lambda x: _sort_key(x.name))
        ],
    }


def _category_or_404(db: Session, category_id: int) -> Category:
    category = (
        db.query(Category)
        .options(selectinload(Category.subcategories))
        .filter(Category.id == category_id)
        .first()
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Catégorie non trouvée")
    return category


def _subcategory_or_404(db: Session, sub_id: int) -> Subcategory:
    sub = db.query(Subcategory).filter(Subcategory.id == sub_id).first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sous-catégorie non trouvée")
    return sub


# ── Catégories ────────────────────────────────────────────
@router.get("/", response_model=List[CategoryResponse])
def get_categories(db: Session = Depends(get_db)):
    """Route publique : catégories avec leurs sous-catégories et le nombre de produits."""
    categories = (
        db.query(Category)
        .options(selectinload(Category.subcategories))
        .all()
    )
    by_cat, by_sub = _counts(db)
    return [_serialize(c, by_cat, by_sub) for c in sorted(categories, key=lambda c: _sort_key(c.name))]


@router.get("/{category_id}", response_model=CategoryResponse)
def get_category_by_id(category_id: int, db: Session = Depends(get_db)):
    by_cat, by_sub = _counts(db)
    return _serialize(_category_or_404(db, category_id), by_cat, by_sub)


@router.post("/", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    request: CategoryCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    name = request.name.strip()
    if db.query(Category).filter(Category.name == name).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Une catégorie avec ce nom existe déjà")
    category = Category(name=name, description=request.description)
    db.add(category)
    db.flush()
    log_action(db, admin, "create", "category", category.id, category.name, commit=False)
    db.commit()
    by_cat, by_sub = _counts(db)
    return _serialize(_category_or_404(db, category.id), by_cat, by_sub)


@router.put("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: int,
    request: CategoryUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    category = _category_or_404(db, category_id)
    before = snapshot(category, ["name", "description"])

    if request.name is not None and request.name.strip() != category.name:
        name = request.name.strip()
        if db.query(Category).filter(Category.name == name).first():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Une catégorie avec ce nom existe déjà")
        category.name = name
    if request.description is not None:
        category.description = request.description

    log_action(db, admin, "update", "category", category.id, category.name,
               diff(before, snapshot(category, ["name", "description"])), commit=False)
    db.commit()
    by_cat, by_sub = _counts(db)
    return _serialize(_category_or_404(db, category.id), by_cat, by_sub)


@router.delete("/{category_id}")
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    category = _category_or_404(db, category_id)
    used = db.query(func.count(Product.id)).filter(Product.category_id == category.id).scalar()
    if used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Impossible de supprimer « {category.name} » : {used} produit(s) l'utilisent encore.",
        )
    log_action(db, admin, "delete", "category", category.id, category.name, commit=False)
    db.delete(category)  # ses sous-catégories (vides) partent avec elle
    db.commit()
    return {"detail": "Catégorie supprimée avec succès"}


# ── Sous-catégories ───────────────────────────────────────
@router.get("/{category_id}/subcategories", response_model=List[SubcategoryResponse])
def list_subcategories(category_id: int, db: Session = Depends(get_db)):
    by_cat, by_sub = _counts(db)
    return _serialize(_category_or_404(db, category_id), by_cat, by_sub)["subcategories"]


@router.post("/{category_id}/subcategories", response_model=SubcategoryResponse, status_code=status.HTTP_201_CREATED)
def create_subcategory(
    category_id: int,
    request: SubcategoryBase,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    category = _category_or_404(db, category_id)
    name = request.name.strip()
    if any(s.name.lower() == name.lower() for s in category.subcategories):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"« {name} » existe déjà dans la catégorie « {category.name} »",
        )
    sub = Subcategory(name=name, category_id=category.id)
    db.add(sub)
    db.flush()
    log_action(db, admin, "create", "subcategory", sub.id, f"{category.name} › {sub.name}", commit=False)
    db.commit()
    return {"id": sub.id, "name": sub.name, "category_id": sub.category_id, "product_count": 0}


@router.put("/subcategories/{sub_id}", response_model=SubcategoryResponse)
def update_subcategory(
    sub_id: int,
    request: SubcategoryBase,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    sub = _subcategory_or_404(db, sub_id)
    name = request.name.strip()
    clash = (
        db.query(Subcategory)
        .filter(Subcategory.category_id == sub.category_id, func.lower(Subcategory.name) == name.lower(),
                Subcategory.id != sub.id)
        .first()
    )
    if clash:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"« {name} » existe déjà dans cette catégorie")
    before = snapshot(sub, ["name"])
    sub.name = name
    log_action(db, admin, "update", "subcategory", sub.id, f"{sub.category.name} › {sub.name}",
               diff(before, snapshot(sub, ["name"])), commit=False)
    db.commit()
    count = db.query(func.count(Product.id)).filter(Product.subcategory_id == sub.id).scalar()
    return {"id": sub.id, "name": sub.name, "category_id": sub.category_id, "product_count": count}


@router.delete("/subcategories/{sub_id}")
def delete_subcategory(
    sub_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    sub = _subcategory_or_404(db, sub_id)
    used = db.query(func.count(Product.id)).filter(Product.subcategory_id == sub.id).scalar()
    if used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Impossible de supprimer « {sub.name} » : {used} produit(s) l'utilisent encore.",
        )
    log_action(db, admin, "delete", "subcategory", sub.id, f"{sub.category.name} › {sub.name}", commit=False)
    db.delete(sub)
    db.commit()
    return {"detail": "Sous-catégorie supprimée"}
