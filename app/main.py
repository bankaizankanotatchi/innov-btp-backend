import json
from contextlib import asynccontextmanager
import boto3
from botocore.client import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import engine, Base, SessionLocal
from app.core.security import get_password_hash
from app.models import User
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.categories import router as categories_router
from app.api.products import router as products_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialisation de la base de données (création des tables)
    Base.metadata.create_all(bind=engine)
    
    # Création du compte administrateur par défaut
    db: Session = SessionLocal()
    try:
        admin_email = "admin@innovbtp.com"
        admin_user = db.query(User).filter(User.email == admin_email).first()
        if not admin_user:
            hashed_pw = get_password_hash("AdminBtp2026!")
            admin_user = User(
                email=admin_email,
                hashed_password=hashed_pw,
                full_name="Administrateur Innov-BTP",
                role="admin",
                is_active=True
            )
            db.add(admin_user)
            db.commit()
            print("[Startup] Compte administrateur créé par défaut : admin@innovbtp.com")
    except Exception as e:
        print(f"[Startup] Erreur création admin : {e}")
    finally:
        db.close()

    # Initialisation de MinIO (vérification et création du bucket avec politique publique)
    try:
        s3_endpoint = f"http://{settings.MINIO_ENDPOINT}" if not settings.MINIO_ENDPOINT.startswith("http") else settings.MINIO_ENDPOINT
        s3_client = boto3.client(
            "s3",
            endpoint_url=s3_endpoint,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1"
        )
        
        # Vérifier si le bucket existe
        try:
            s3_client.head_bucket(Bucket=settings.MINIO_BUCKET_NAME)
            print(f"[Startup] Le bucket MinIO '{settings.MINIO_BUCKET_NAME}' existe déjà.")
        except Exception:
            # Créer le bucket
            s3_client.create_bucket(Bucket=settings.MINIO_BUCKET_NAME)
            print(f"[Startup] Bucket MinIO '{settings.MINIO_BUCKET_NAME}' créé.")
            
            # Définir la politique d'accès en lecture publique
            bucket_policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "PublicRead",
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{settings.MINIO_BUCKET_NAME}/*"]
                    }
                ]
            }
            s3_client.put_bucket_policy(
                Bucket=settings.MINIO_BUCKET_NAME,
                Policy=json.dumps(bucket_policy)
            )
            print(f"[Startup] Politique publique définie pour le bucket '{settings.MINIO_BUCKET_NAME}'.")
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

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "Innov-BTP API"}
