import json
from contextlib import asynccontextmanager
import boto3
from botocore.client import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine, Base, SessionLocal
from app.core.security import get_password_hash
from app.models import User
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.categories import router as categories_router
from app.api.products import router as products_router
from app.api.projects import router as projects_router
from app.api.gallery import router as gallery_router
from app.api.audit import router as audit_router
from app.api.uploads import router as uploads_router
from app.api.settings import router as settings_router
from app.api.contact import router as contact_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialisation de la base de données (création des tables)
    Base.metadata.create_all(bind=engine)
    # Migration légère : l'intitulé des photos est devenu facultatif
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE gallery_photos ALTER COLUMN title DROP NOT NULL"))
            # Produits : sous-catégorie facultative, code article, second prix de vente
            conn.execute(text(
                "ALTER TABLE products ADD COLUMN IF NOT EXISTS subcategory_id INTEGER "
                "REFERENCES subcategories(id) ON DELETE SET NULL"
            ))
            conn.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS reference VARCHAR"))
            conn.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS price_2 DOUBLE PRECISION"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_products_subcategory_id ON products (subcategory_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_products_reference ON products (reference)"))
    
    # Création du compte administrateur initial (identifiants lus depuis l'environnement)
    db: Session = SessionLocal()
    try:
        admin_user = db.query(User).filter(User.email == settings.ADMIN_EMAIL).first()
        if not admin_user:
            if not settings.ADMIN_PASSWORD:
                print("[Startup] ADMIN_PASSWORD absent : aucun compte admin créé.")
            else:
                db.add(User(
                    email=settings.ADMIN_EMAIL,
                    hashed_password=get_password_hash(settings.ADMIN_PASSWORD),
                    full_name="Administrateur Innov-BTP",
                    role="admin",
                    is_active=True
                ))
                db.commit()
                print(f"[Startup] Compte administrateur créé : {settings.ADMIN_EMAIL}")
    except Exception as e:
        print(f"[Startup] Erreur création admin : {e}")
    finally:
        db.close()

    # Initialisation de MinIO (vérification et création du bucket avec politique publique)
    try:
        s3_client = boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1"
        )
        try:
            s3_client.head_bucket(Bucket=settings.MINIO_BUCKET_NAME)
        except Exception:
            s3_client.create_bucket(Bucket=settings.MINIO_BUCKET_NAME)
            print(f"[Startup] Bucket MinIO '{settings.MINIO_BUCKET_NAME}' créé.")
        # Lecture publique des fichiers uniquement (pas de listing du bucket)
        bucket_policy = json.dumps({
            "Version": "2012-10-17",
            "Statement": [{
                "Sid": "PublicRead",
                "Effect": "Allow",
                "Principal": "*",
                "Action": ["s3:GetObject"],
                "Resource": [f"arn:aws:s3:::{settings.MINIO_BUCKET_NAME}/*"]
            }]
        })
        s3_client.put_bucket_policy(Bucket=settings.MINIO_BUCKET_NAME, Policy=bucket_policy)
    except Exception as e:
        print(f"[Startup] Impossible d'initialiser le bucket MinIO : {e}")
        
    yield
    # Code d'arrêt (si nécessaire)

app = FastAPI(
    title="Innov-BTP API",
    description="API de gestion de boutique de quincaillerie et d'administration des produits",
    version="1.0.0",
    lifespan=lifespan
)

# Configuration de CORS pour le frontend Next.js
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Autorise tous les serveurs en dev (ou spécifiquement ["http://localhost:3000"])
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Enregistrement des routes de l'API
app.include_router(auth_router, prefix="/api/auth", tags=["Authentication"])
app.include_router(users_router, prefix="/api/users", tags=["Users"])
app.include_router(categories_router, prefix="/api/categories", tags=["Categories"])
app.include_router(products_router, prefix="/api/products", tags=["Products"])
app.include_router(projects_router, prefix="/api/projects", tags=["Projects"])
app.include_router(gallery_router, prefix="/api/gallery", tags=["Gallery"])
app.include_router(audit_router, prefix="/api/audit-logs", tags=["Audit"])
app.include_router(uploads_router, prefix="/api/uploads", tags=["Uploads"])
app.include_router(contact_router, prefix="/api/contact-messages", tags=["Contact"])
app.include_router(settings_router, prefix="/api/settings", tags=["Settings"])

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "Innov-BTP API"}
