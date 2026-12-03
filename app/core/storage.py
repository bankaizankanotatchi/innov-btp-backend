import os
import uuid

import boto3
from botocore.client import Config
from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.MINIO_ENDPOINT,
        aws_access_key_id=settings.MINIO_ACCESS_KEY,
        aws_secret_access_key=settings.MINIO_SECRET_KEY,
        config=Config(signature_version="s3v4"),
        region_name="us-east-1",
    )


def upload_image(file: UploadFile, folder: str = "") -> str:
    """Téléverse une image dans MinIO et retourne son URL publique."""
    file_ext = os.path.splitext(file.filename or "")[1].lower()
    if file_ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Format de fichier non supporté. Formats valides: jpg, jpeg, png, webp, gif",
        )

    file.file.seek(0, os.SEEK_END)
    size = file.file.tell()
    file.file.seek(0)
    if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image trop lourde (max {settings.MAX_UPLOAD_MB} Mo)",
        )

    prefix = f"{folder.strip('/')}/" if folder else ""
    key = f"{prefix}{uuid.uuid4()}{file_ext}"

    try:
        get_s3_client().upload_fileobj(
            file.file,
            settings.MINIO_BUCKET_NAME,
            key,
            ExtraArgs={"ContentType": file.content_type or "application/octet-stream"},
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur lors du téléversement de l'image : {e}",
        )

    return f"{settings.MINIO_EXTERNAL_URL}/{settings.MINIO_BUCKET_NAME}/{key}"
