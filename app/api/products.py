from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_
from app.core.database import get_db
from app.api.deps import get_current_editor
from app.models import Product, Category, User
from app.schemas import ProductResponse, ProductCreate, ProductUpdate, PaginatedProducts
from app.core.audit import diff, log_action, resolve_names, snapshot
from app.core.storage import upload_image as store_image

PRODUCT_FIELDS = ["name", "description", "price", "stock", "image_url", "category_id", "is_active"]

router = APIRouter()

# Route publique de listing avec filtres et recherche
@router.get("/", response_model=PaginatedProducts)
def get_products(
    page: int = Query(1, ge=1),
    size: int = Query(9, ge=1),
    q: Optional[str] = Query(None),
    category_id: Optional[int] = Query(None),
    min_price: Optional[float] = Query(None),
    max_price: Optional[float] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Product).filter(Product.is_active == True)
    
    if q:
        query = query.filter(
            or_(
                Product.name.ilike(f"%{q}%"),
                Product.description.ilike(f"%{q}%")
            )
        )
        
    if category_id:
        query = query.filter(Product.category_id == category_id)
        
    if min_price is not None:
        query = query.filter(Product.price >= min_price)
        
    if max_price is not None:
        query = query.filter(Product.price <= max_price)
        
    total = query.count()
    pages = (total + size - 1) // size if total > 0 else 1
    
    offset = (page - 1) * size
    products = query.order_by(Product.id.desc()).offset(offset).limit(size).all()
    
    return {
        "items": products,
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
    return db.query(Product).order_by(Product.id.desc()).all()

# Route publique (détail)
@router.get("/{product_id}", response_model=ProductResponse)
def get_product(product_id: int, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
    return product

# Routes protégées Admin
@router.post("/", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    request: ProductCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor)
):
    if request.category_id:
        category = db.query(Category).filter(Category.id == request.category_id).first()
        if not category:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Catégorie associée non trouvée"
            )
            
    product = Product(
        name=request.name,
        description=request.description,
        price=request.price,
        stock=request.stock,
        image_url=request.image_url,
        category_id=request.category_id,
        is_active=request.is_active
    )
    db.add(product)
    db.flush()
    log_action(db, admin, "create", "product", product.id, product.name, commit=False)
    db.commit()
    db.refresh(product)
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

    if request.category_id is not None:
        if request.category_id == 0:  # Option pour enlever la catégorie
            product.category_id = None
        else:
            category = db.query(Category).filter(Category.id == request.category_id).first()
            if not category:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Catégorie associée non trouvée"
                )
            product.category_id = request.category_id

    for key, value in request.model_dump(exclude_unset=True, exclude={"category_id"}).items():
        setattr(product, key, value)

    log_action(db, admin, "update", "product", product.id, product.name,
               resolve_names(db, diff(before, snapshot(product, PRODUCT_FIELDS)), "category_id", Category),
               commit=False)
    db.commit()
    db.refresh(product)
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
