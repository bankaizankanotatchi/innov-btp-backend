from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import get_current_editor
from app.models import Category, User
from app.schemas import CategoryResponse, CategoryCreate, CategoryUpdate
from app.core.audit import diff, log_action, snapshot

router = APIRouter()

# Route publique
@router.get("/", response_model=List[CategoryResponse])
def get_categories(db: Session = Depends(get_db)):
    categories = db.query(Category).order_by(Category.name.asc()).all()
    return categories

# Route publique (détail)
@router.get("/{category_id}", response_model=CategoryResponse)
def get_category_by_id(category_id: int, db: Session = Depends(get_db)):
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catégorie non trouvée"
        )
    return category

# Routes protégées par rôle Admin
@router.post("/", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    request: CategoryCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    existing = db.query(Category).filter(Category.name == request.name).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Une catégorie avec ce nom existe déjà"
        )
    category = Category(
        name=request.name,
        description=request.description
    )
    db.add(category)
    db.flush()
    log_action(db, admin, "create", "category", category.id, category.name, commit=False)
    db.commit()
    db.refresh(category)
    return category

@router.put("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: int,
    request: CategoryUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catégorie non trouvée"
        )
    before = snapshot(category, ["name", "description"])

    if request.name is not None and request.name != category.name:
        existing = db.query(Category).filter(Category.name == request.name).first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Une catégorie avec ce nom existe déjà"
            )
        category.name = request.name
        
    if request.description is not None:
        category.description = request.description

    log_action(db, admin, "update", "category", category.id, category.name,
               diff(before, snapshot(category, ["name", "description"])), commit=False)
    db.commit()
    db.refresh(category)
    return category

@router.delete("/{category_id}")
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catégorie non trouvée"
        )
    log_action(db, admin, "delete", "category", category.id, category.name, commit=False)
    db.delete(category)
    db.commit()
    return {"detail": "Catégorie supprimée avec succès"}
