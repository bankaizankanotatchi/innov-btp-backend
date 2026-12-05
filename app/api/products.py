from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func, or_
from app.core.database import get_db
from app.api.deps import get_current_editor
from app.models import Product, Category, Subcategory, User
from app.schemas import ProductResponse, ProductCreate, ProductUpdate, PaginatedProducts
from app.core.audit import diff, log_action, resolve_names, snapshot
from app.core.storage import upload_image as store_image
from app.core.pricing import get_price_mode, with_display_price

PRODUCT_FIELDS = ["reference", "name", "description", "price", "price_2", "stock", "image_url",
                  "category_id", "subcategory_id", "is_active"]


def _resolve_classification(db: Session, category_id: int | None, subcategory_id: int | None) -> tuple[int | None, int | None]:
    """Valide le couple catégorie / sous-catégorie.

    - La sous-catégorie est facultative.
    - Si elle est donnée, elle doit appartenir à la catégorie (la catégorie est déduite si absente).
    """
    if category_id:
        if not db.query(Category).filter(Category.id == category_id).first():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Catégorie associée non trouvée")
    if subcategory_id:
        sub = db.query(Subcategory).filter(Subcategory.id == subcategory_id).first()
        if not sub:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Sous-catégorie non trouvée")
        if category_id and sub.category_id != category_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cette sous-catégorie n'appartient pas à la catégorie choisie",
            )
        category_id = sub.category_id
    return category_id or None, subcategory_id or None


def _with_relations(query):
    return query.options(selectinload(Product.category), selectinload(Product.subcategory))

router = APIRouter()

# Route publique de listing avec filtres et recherche
@router.get("/", response_model=PaginatedProducts)
def get_products(
    page: int = Query(1, ge=1),
    size: int = Query(9, ge=1),
    q: Optional[str] = Query(None),
    category_id: Optional[int] = Query(None),
    subcategory_id: Optional[int] = Query(None),
    min_price: Optional[float] = Query(None),
    max_price: Optional[float] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Product).filter(Product.is_active == True)
    
    if q:
        query = query.filter(
            or_(
                Product.name.ilike(f"%{q}%"),
                Product.description.ilike(f"%{q}%"),
                Product.reference.ilike(f"%{q}%")
            )
        )
        
    if category_id:
        query = query.filter(Product.category_id == category_id)

    if subcategory_id:
        query = query.filter(Product.subcategory_id == subcategory_id)
        
    # Le filtre porte sur le prix réellement affiché (Prix 1 ou Prix 2 selon le réglage)
    mode = get_price_mode(db)
    first, second = (Product.price, Product.price_2) if mode == "1" else (Product.price_2, Product.price)
    shown = func.coalesce(func.nullif(first, 0), func.nullif(second, 0), 0)
    if min_price is not None:
        query = query.filter(shown >= min_price)

    if max_price is not None:
        query = query.filter(shown <= max_price)
        
    total = query.count()
    pages = (total + size - 1) // size if total > 0 else 1
    
    offset = (page - 1) * size
    products = _with_relations(query).order_by(Product.id.desc()).offset(offset).limit(size).all()
    
    return {
        "items": with_display_price(db, products, mode),
        "total": total,
        "page": page,
        "size": size,
        "pages": pages
    }

# Route d'administration pour lister TOUS les produits (actifs ou non) sans pagination complexe
@router.get("/all-admin", response_model=List[ProductResponse])
def get_products_admin(
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    return with_display_price(db, _with_relations(db.query(Product)).order_by(Product.id.desc()).all())

# Route publique (détail)
@router.get("/{product_id}", response_model=ProductResponse)
def get_product(product_id: int, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
    with_display_price(db, [product])
    return product

# Routes protégées Admin
@router.post("/", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    request: ProductCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    category_id, subcategory_id = _resolve_classification(db, request.category_id, request.subcategory_id)
    product = Product(
        **request.model_dump(exclude={"category_id", "subcategory_id"}),
        category_id=category_id,
        subcategory_id=subcategory_id,
    )
    db.add(product)
    db.flush()
    log_action(db, admin, "create", "product", product.id, product.name, commit=False)
    db.commit()
    db.refresh(product)
    with_display_price(db, [product])
    return product

@router.put("/{product_id}", response_model=ProductResponse)
def update_product(
    product_id: int,
    request: ProductUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
    before = snapshot(product, PRODUCT_FIELDS)

    data = request.model_dump(exclude_unset=True)
    if "category_id" in data or "subcategory_id" in data:
        # 0 ou null = retirer ; changer de catégorie sans préciser de sous-catégorie la retire
        cat = data.get("category_id", product.category_id) or None
        if "subcategory_id" in data:
            sub = data["subcategory_id"] or None
        else:
            sub = product.subcategory_id if cat == product.category_id else None
        product.category_id, product.subcategory_id = _resolve_classification(db, cat, sub)

    for key, value in data.items():
        if key not in ("category_id", "subcategory_id"):
            setattr(product, key, value)

    log_action(db, admin, "update", "product", product.id, product.name,
               resolve_names(db, resolve_names(db, diff(before, snapshot(product, PRODUCT_FIELDS)), "category_id", Category),
                             "subcategory_id", Subcategory, new_field="subcategory"),
               commit=False)
    db.commit()
    db.refresh(product)
    with_display_price(db, [product])
    return product

@router.delete("/{product_id}")
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
    log_action(db, admin, "delete", "product", product.id, product.name, commit=False)
    db.delete(product)
    db.commit()
    return {"detail": "Produit supprimé avec succès"}

@router.post("/upload-image")
def upload_image(
    file: UploadFile = File(...),
    admin: User = Depends(get_current_editor)
):
    return {"image_url": store_image(file, "products")}
