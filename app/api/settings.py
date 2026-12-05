from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_editor
from app.core.audit import log_action
from app.core.database import get_db
from app.core.pricing import get_price_mode, set_price_mode
from app.models import User

router = APIRouter()

LABELS = {"1": "Prix 1", "2": "Prix 2"}


class PriceMode(BaseModel):
    price_mode: str = Field(pattern="^(1|2)$")


@router.get("/price-mode", response_model=PriceMode)
def read_price_mode(db: Session = Depends(get_db)):
    """Route publique : quel prix le site affiche."""
    return {"price_mode": get_price_mode(db)}


@router.put("/price-mode", response_model=PriceMode)
def update_price_mode(
    request: PriceMode,
    db: Session = Depends(get_db),
    editor: User = Depends(get_current_editor),
):
    before = get_price_mode(db)
    if request.price_mode != before:
        set_price_mode(db, request.price_mode)
        log_action(db, editor, "update", "setting", None, "Prix affiché sur le site",
                   {"price_mode": [LABELS[before], LABELS[request.price_mode]]}, commit=False)
        db.commit()
    return {"price_mode": request.price_mode}
