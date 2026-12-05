"""Choix du prix affiché aux clients : « Prix 1 » ou « Prix 2 », avec repli sur l'autre."""
from typing import Iterable

from sqlalchemy.orm import Session

from app.models import Product, SiteSetting

PRICE_MODE_KEY = "price_mode"
PRICE_MODES = ("1", "2")


def get_price_mode(db: Session) -> str:
    row = db.query(SiteSetting).filter(SiteSetting.key == PRICE_MODE_KEY).first()
    return row.value if row and row.value in PRICE_MODES else "1"


def set_price_mode(db: Session, mode: str) -> None:
    row = db.query(SiteSetting).filter(SiteSetting.key == PRICE_MODE_KEY).first()
    if row:
        row.value = mode
    else:
        db.add(SiteSetting(key=PRICE_MODE_KEY, value=mode))


def display_price(product: Product, mode: str) -> float:
    """Mode 1 : prix 1, sinon prix 2, sinon 0. Mode 2 : prix 2, sinon prix 1, sinon 0.
    Un prix à 0 ou vide est considéré comme absent."""
    p1 = product.price if product.price else None
    p2 = product.price_2 if product.price_2 else None
    first, second = (p1, p2) if mode == "1" else (p2, p1)
    return float(first if first is not None else second if second is not None else 0)


def with_display_price(db: Session, products: Iterable[Product], mode: str | None = None):
    """Ajoute `display_price` (attribut non persistant) à chaque produit pour la réponse API."""
    mode = mode or get_price_mode(db)
    for p in products:
        p.display_price = display_price(p, mode)
    return products
