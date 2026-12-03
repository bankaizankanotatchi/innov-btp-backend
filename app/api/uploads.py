from fastapi import APIRouter, Depends, File, Query, UploadFile

from app.api.deps import get_current_editor
from app.core.storage import upload_image
from app.models import User

router = APIRouter()

ALLOWED_FOLDERS = {"products", "projects", "gallery"}


@router.post("/image")
def upload_image_route(
    file: UploadFile = File(...),
    folder: str = Query("gallery"),
    admin: User = Depends(get_current_editor),
):
    if folder not in ALLOWED_FOLDERS:
        folder = "gallery"
    return {"image_url": upload_image(file, folder)}
