"""Historique des actions effectuées dans le dashboard (façon Odoo)."""
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.models import AuditLog, User

# Champs jamais journalisés en clair
SENSITIVE_FIELDS = {"hashed_password", "password"}


def _serialize(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def snapshot(obj: Any, fields: Iterable[str]) -> dict:
    """Capture l'état des champs d'un objet avant modification."""
    return {f: _serialize(getattr(obj, f, None)) for f in fields}


def diff(before: dict, after: dict) -> dict:
    """Retourne {champ: [ancienne, nouvelle]} pour chaque champ modifié."""
    changes = {}
    for field, old in before.items():
        new = after.get(field)
        if old != new:
            if field in SENSITIVE_FIELDS:
                changes[field] = ["••••", "••••"]
            else:
                changes[field] = [old, new]
    return changes


def log_action(
    db: Session,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    entity_label: str | None,
    changes: dict | None = None,
    commit: bool = True,
) -> None:
    """Enregistre une entrée d'historique.

    action: "create" | "update" | "delete" | "status"
    entity_type: "product" | "category" | "user" | "project" | "gallery_photo" | ...
    """
    if action == "update" and not changes:
        return
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            user_name=(user.full_name or user.email) if user else "Système",
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_label=entity_label,
            changes=changes or None,
        )
    )
    if commit:
        db.commit()


def resolve_names(db: Session, changes: dict, field: str, model, label_attr: str = "name", new_field: str = "category") -> dict:
    """Remplace des IDs par des libellés lisibles dans un diff (ex. category_id → category)."""
    if field not in changes:
        return changes
    names = []
    for value in changes.pop(field):
        if value is None:
            names.append(None)
        else:
            obj = db.get(model, value)
            names.append(getattr(obj, label_attr) if obj else f"#{value}")
    changes[new_field] = names
    return changes
