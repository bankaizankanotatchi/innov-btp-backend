"""Envoi d'emails (réponses aux messages de contact).

Deux transports, au choix via le .env :
- Resend (API HTTPS) si RESEND_API_KEY est défini — recommandé, aucun port SMTP requis ;
- SMTP classique sinon (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_USE_SSL).
Dans les deux cas SMTP_FROM est l'adresse d'expédition (domaine vérifié chez Resend).
"""
import json
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from fastapi import HTTPException, status

from app.core.config import settings

RESEND_URL = "https://api.resend.com/emails"


def smtp_configured() -> bool:
    return bool(settings.SMTP_FROM and (settings.RESEND_API_KEY or settings.SMTP_HOST))


def _send_resend(*, to: str, subject: str, body: str, sender: str, reply_to: str | None) -> None:
    payload = {"from": sender, "to": [to], "subject": subject, "text": body}
    if reply_to:
        payload["reply_to"] = reply_to
    req = urllib.request.Request(
        RESEND_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {settings.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "innov-backend/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("message") or e.reason
        except Exception:
            detail = e.reason
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Échec de l'envoi de l'email (Resend {e.code}) : {detail}",
        )
    except (urllib.error.URLError, OSError) as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Échec de l'envoi de l'email : {e}",
        )


def _send_smtp(*, to: str, subject: str, body: str, sender: str, reply_to: str | None) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)

    try:
        if settings.SMTP_USE_SSL:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT,
                                  context=ssl.create_default_context(), timeout=20) as server:
                if settings.SMTP_USER:
                    server.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
                server.ehlo()
                if server.has_extn("starttls"):
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                if settings.SMTP_USER:
                    server.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
                server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Échec de l'envoi de l'email : {e}",
        )


def send_email(*, to: str, subject: str, body: str, sender_name: str, reply_to: str | None = None) -> None:
    """Envoie un email texte. Lève une HTTPException lisible si l'envoi échoue."""
    if not smtp_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="L'envoi d'email n'est pas configuré sur le serveur (RESEND_API_KEY ou SMTP manquant).",
        )
    sender = formataddr((sender_name, settings.SMTP_FROM))
    if settings.RESEND_API_KEY:
        _send_resend(to=to, subject=subject, body=body, sender=sender, reply_to=reply_to)
    else:
        _send_smtp(to=to, subject=subject, body=body, sender=sender, reply_to=reply_to)
