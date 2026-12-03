"""Envoi d'emails (réponses aux messages de contact).

Trois transports, choisis via le .env (premier renseigné gagne) :
- Brevo (API HTTPS) si BREVO_API_KEY est défini ;
- Resend (API HTTPS) si RESEND_API_KEY est défini ;
- SMTP classique sinon (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_USE_SSL).
SMTP_FROM est toujours l'adresse d'expédition (expéditeur vérifié chez Brevo/Resend).
"""
import html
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
BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def smtp_configured() -> bool:
    return bool(settings.SMTP_FROM and (settings.BREVO_API_KEY or settings.RESEND_API_KEY or settings.SMTP_HOST))


def _post_json(url: str, payload: dict, headers: dict, provider: str) -> None:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "innov-backend/1.0", **headers},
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
            detail=f"Échec de l'envoi de l'email ({provider} {e.code}) : {detail}",
        )
    except (urllib.error.URLError, OSError) as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Échec de l'envoi de l'email : {e}",
        )


def _send_brevo(*, to: str, subject: str, body: str, sender_name: str, reply_to: str | None) -> None:
    # Brevo exige htmlContent : on envoie le texte échappé, sauts de ligne conservés.
    html_body = "<div style=\"font-family:Arial,sans-serif;font-size:14px;line-height:1.5\">" \
        + html.escape(body).replace("\n", "<br>") + "</div>"
    payload = {
        "sender": {"name": sender_name, "email": settings.SMTP_FROM},
        "to": [{"email": to}],
        "subject": subject,
        "htmlContent": html_body,
        "textContent": body,
    }
    if reply_to:
        payload["replyTo"] = {"email": reply_to}
    _post_json(BREVO_URL, payload, {"api-key": settings.BREVO_API_KEY}, "Brevo")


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
    if settings.BREVO_API_KEY:
        _send_brevo(to=to, subject=subject, body=body, sender_name=sender_name,
                    reply_to=reply_to or settings.SMTP_FROM)
        return
    sender = formataddr((sender_name, settings.SMTP_FROM))
    if settings.RESEND_API_KEY:
        _send_resend(to=to, subject=subject, body=body, sender=sender, reply_to=reply_to)
    else:
        _send_smtp(to=to, subject=subject, body=body, sender=sender, reply_to=reply_to)
