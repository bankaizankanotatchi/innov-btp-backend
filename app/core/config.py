from pydantic_settings import BaseSettings
from pydantic import ConfigDict

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://btp_user:btp_password@localhost:5432/btp_db"

    MINIO_ENDPOINT: str = "http://btp_minio_storage:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_NAME: str = "products"
    MINIO_EXTERNAL_URL: str = "http://localhost:9000"
    MAX_UPLOAD_MB: int = 10

    JWT_SECRET: str = "supersecretjwtkeythatissufficientlylongandsecure123456"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 5
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Compte administrateur créé au premier démarrage (si absent de la base)
    ADMIN_EMAIL: str = "admin@innovbtp.com"
    ADMIN_PASSWORD: str | None = None

    # Envoi des réponses aux messages de contact
    COMPANY_NAME: str = "Innov-BTP SARL"
    BREVO_API_KEY: str | None = None
    RESEND_API_KEY: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None
    SMTP_REPLY_TO: str | None = None
    SMTP_USE_SSL: bool = False

    model_config = ConfigDict(
        env_file=".env",
        extra="ignore"
    )

settings = Settings()
