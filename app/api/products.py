from typing import List, Optional
import uuid
import os
import boto3
from botocore.client import Config
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_
from app.core.database import get_db
from app.api.deps import get_current_admin
from app.models import Product, Category, User
from app.schemas import ProductResponse, ProductCreate, ProductUpdate, PaginatedProducts
from app.core.config import settings

router = APIRouter()

# Initialisation du client S3 pour MinIO
s3_client = boto3.client(
    "s3",
    endpoint_url=f"http://{settings.MINIO_ENDPOINT}" if not settings.MINIO_ENDPOINT.startswith("http") else settings.MINIO_ENDPOINT,
    aws_access_key_id=settings.MINIO_ACCESS_KEY,
    aws_secret_access_key=settings.MINIO_SECRET_KEY,
    config=Config(signature_version="s3v4"),
    region_name="us-east-1"
)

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
    admin: User = Depends(get_current_admin)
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
    admin: User = Depends(get_current_admin)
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
    db.commit()
    db.refresh(product)
    return product

@router.put("/{product_id}", response_model=ProductResponse)
def update_product(
    product_id: int,
    request: ProductUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
        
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
        
    db.commit()
    db.refresh(product)
    return product

@router.delete("/{product_id}")
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit non trouvé"
        )
    db.delete(product)
    db.commit()
    return {"detail": "Produit supprimé avec succès"}

@router.post("/upload-image")
def upload_image(
    file: UploadFile = File(...),
    admin: User = Depends(get_current_admin)
):
    # Vérifier l'extension
    file_ext = os.path.splitext(file.filename)[1].lower()
    if file_ext not in [".jpg", ".jpeg", ".png", ".webp", ".gif"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Format de fichier non supporté. Formats valides: jpg, jpeg, png, webp, gif"
        )
        
    # Générer un nom unique
    unique_filename = f"{uuid.uuid4()}{file_ext}"
    
    try:
        # Uploader sur MinIO
        s3_client.upload_fileobj(
            file.file,
            settings.MINIO_BUCKET_NAME,
            unique_filename,
            ExtraArgs={"ContentType": file.content_type}
        )
        
        # URL externe d'accès public
        image_url = f"{settings.MINIO_EXTERNAL_URL}/{settings.MINIO_BUCKET_NAME}/{unique_filename}"
        
        return {"image_url": image_url}
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur lors du téléversement de l'image : {str(e)}"
        )
