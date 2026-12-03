from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_editor
from app.core.audit import log_action
from app.core.config import settings
from app.core.database import get_db
from app.core.mailer import send_email
from app.models import ContactMessage, ContactReply, User
from app.schemas import (
    ContactMessageCreate,
    ContactMessageDetail,
    ContactReadUpdate,
    ContactReplyCreate,
    PaginatedContactMessages,
)

router = APIRouter()


def _message_or_404(db: Session, message_id: int) -> ContactMessage:
    message = (
        db.query(ContactMessage)
        .options(selectinload(ContactMessage.replies))
        .filter(ContactMessage.id == message_id)
        .first()
    )
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message introuvable")
    return message


# ── Public : formulaire de contact / devis du site ─────────────
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_message(request: ContactMessageCreate, db: Session = Depends(get_db)):
    if request.website:  # champ piège anti-robots, invisible pour les humains
        return {"detail": "Message reçu"}
    data = request.model_dump(exclude={"website"})
    db.add(ContactMessage(**data))
    db.commit()
    return {"detail": "Message reçu"}


# ── Administration ─────────────────────────────────────────────
@router.get("/", response_model=PaginatedContactMessages)
def list_messages(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    unread: bool = Query(False),
    q: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    query = db.query(ContactMessage)
    if unread:
        query = query.filter(ContactMessage.is_read.is_(False))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(
            ContactMessage.name.ilike(like),
            ContactMessage.email.ilike(like),
            ContactMessage.message.ilike(like),
        ))
    total = query.count()
    items = (
        query.options(selectinload(ContactMessage.replies))
        .order_by(ContactMessage.created_at.desc(), ContactMessage.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    unread_count = db.query(func.count(ContactMessage.id)).filter(ContactMessage.is_read.is_(False)).scalar()
    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "pages": max(1, (total + size - 1) // size),
        "unread_count": unread_count,
    }


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), admin: User = Depends(get_current_editor)):
    count = db.query(func.count(ContactMessage.id)).filter(ContactMessage.is_read.is_(False)).scalar()
    return {"count": count}


@router.get("/{message_id}", response_model=ContactMessageDetail)
def get_message(message_id: int, db: Session = Depends(get_db), admin: User = Depends(get_current_editor)):
    return _message_or_404(db, message_id)


@router.patch("/{message_id}/read", response_model=ContactMessageDetail)
def set_read(
    message_id: int,
    request: ContactReadUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    message = _message_or_404(db, message_id)
    message.is_read = request.is_read
    message.read_at = datetime.now(timezone.utc) if request.is_read else None
    db.commit()
    return _message_or_404(db, message_id)


@router.post("/{message_id}/reply", response_model=ContactMessageDetail)
def reply(
    message_id: int,
    request: ContactReplyCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_editor),
):
    message = _message_or_404(db, message_id)
    author = admin.full_name or admin.email
    company = settings.COMPANY_NAME

    original = "\n".join(f"> {line}" for line in message.message.splitlines())
    body = (
        f"Bonjour {message.name},\n\n"
        f"{request.body.strip()}\n\n"
        f"Cordialement,\n{author}\n{company}\n\n"
        f"---\nVotre message du {message.created_at:%d/%m/%Y} :\n{original}\n"
    )
    send_email(
        to=message.email,
        subject=f"Réponse à votre message — {company}",
        body=body,
        sender_name=f"{author} — {company}",
        reply_to=settings.SMTP_REPLY_TO or None,
    )

    db.add(ContactReply(message_id=message.id, user_id=admin.id, user_name=author, body=request.body.strip()))
    message.is_read = True
    message.read_at = message.read_at or datetime.now(timezone.utc)
    log_action(db, admin, "reply", "contact_message", message.id, f"{message.name} <{message.email}>", commit=False)
    db.commit()
    return _message_or_404(db, message_id)


@router.delete("/{message_id}")
def delete_message(message_id: int, db: Session = Depends(get_db), admin: User = Depends(get_current_editor)):
    message = _message_or_404(db, message_id)
    log_action(db, admin, "delete", "contact_message", message.id, f"{message.name} <{message.email}>", commit=False)
    db.delete(message)
    db.commit()
    return {"detail": "Message supprimé"}
