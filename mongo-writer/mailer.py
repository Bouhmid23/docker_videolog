"""Envoi d'e-mails SMTP asynchrone avec fallback si SMTP_HOST n'est pas configuré."""
import html
import logging
import os
from email.message import EmailMessage

import aiosmtplib

from email_layout import MUTED, OK, paragraph, quote, render

log = logging.getLogger(__name__)

SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", "Videolog <noreply@videolog.app>").strip()
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "false").strip().lower() == "true"


def smtp_configured() -> bool:
    return bool(SMTP_HOST)


async def send_invitation_email(
    to_email: str,
    org_name: str,
    role: str,
    invite_url: str,
    inviter_name: str,
) -> bool:
    """Envoie l'e-mail d'invitation. Retourne True si envoyé, False si fallback manuel."""
    if not smtp_configured():
        log.info(
            "SMTP non configuré ; lien d'invitation généré pour %s (%s) : %s",
            to_email,
            org_name,
            invite_url,
        )
        return False

    role_label = "coach" if role == "coach" else "athlète"
    subject = f"Invitation à rejoindre {org_name} sur Videolog"

    text_body = (
        f"Bonjour,\n\n"
        f"{inviter_name} vous invite à rejoindre {org_name} sur Videolog en tant que {role_label}.\n\n"
        f"Ouvrez ce lien pour créer ou relier votre compte (valable 7 jours) :\n"
        f"{invite_url}\n\n"
        + (
            ""
            if role == "coach"
            else "Ensuite, installez l'application Videolog sur votre téléphone Android et "
            "connectez-vous avec cette même adresse e-mail.\n\n"
        )
        + "Videolog est réservé aux personnes âgées de 15 ans et plus.\n"
    )

    safe_org = html.escape(org_name)
    content = paragraph(
        f"<strong>{html.escape(inviter_name)}</strong> vous invite à rejoindre <strong>{safe_org}</strong> "
        f"en tant que <strong>{role_label}</strong>."
    )
    html_body = render(
        title=f"Rejoignez {org_name}",
        preview=f"{inviter_name} vous invite sur VideoLog.",
        content_html=content,
        button=("Accepter l'invitation", invite_url),
        note=None
        if role == "coach"
        else "Ensuite, installez l'application VideoLog sur votre téléphone Android et connectez-vous "
        "avec cette même adresse e-mail.",
        footer="Ce lien expire dans 7 jours. L'inscription est réservée aux personnes de 15 ans et plus.",
    )

    return await _send_email(to_email, subject, text_body, html_body)


async def _send_email(to_email: str, subject: str, text_body: str, html_body: str) -> bool:
    if not smtp_configured():
        log.info("SMTP non configuré ; e-mail ignoré pour %s (%s)", to_email, subject)
        return False
    msg = EmailMessage()
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    try:
        await aiosmtplib.send(
            msg,
            hostname=SMTP_HOST,
            port=SMTP_PORT,
            username=SMTP_USER or None,
            password=SMTP_PASSWORD or None,
            use_tls=SMTP_USE_TLS,
            start_tls=not SMTP_USE_TLS,
            timeout=10,
        )
        return True
    except Exception:
        log.exception("Échec de l'envoi SMTP vers %s", to_email)
        return False


async def send_comment_notification_email(
    to_email: str,
    author_name: str,
    item_title: str,
    comment_body: str,
    item_url: str,
) -> bool:
    """Envoie un e-mail lors d'un nouveau commentaire coach/athlète."""
    subject = f"Nouveau message sur « {item_title} » — Videolog"
    text_body = (
        f"Bonjour,\n\n"
        f"{author_name} a commenté « {item_title} » :\n\n"
        f"\"{comment_body}\"\n\n"
        f"Voir dans Videolog : {item_url}\n"
    )
    html_body = render(
        title="Vous avez un nouveau message",
        preview=f"{author_name} : {comment_body[:80]}",
        content_html=paragraph(
            f"<strong>{html.escape(author_name)}</strong> a écrit à propos de "
            f"<strong>{html.escape(item_title)}</strong> :"
        )
        + quote(comment_body),
        button=("Répondre dans VideoLog", item_url),
    )
    return await _send_email(to_email, subject, text_body, html_body)


async def send_coach_missing_email(
    to_email: str,
    athlete_names: str,
    session_title: str,
    session_url: str,
) -> bool:
    """Prévient le coach qu'un athlète l'attend dans une session live."""
    subject = f"Vous êtes attendu sur « {session_title} » — Videolog"
    text_body = (
        f"Bonjour,\n\n"
        f"{athlete_names} a rejoint la session « {session_title} » et vous n'y êtes pas encore.\n\n"
        f"Rejoindre la session : {session_url}\n"
    )
    html_body = render(
        title="Vous êtes attendu en session",
        preview=f"{athlete_names} attend sur {session_title}.",
        content_html=paragraph(
            f"<strong>{html.escape(athlete_names)}</strong> a rejoint la session "
            f"<strong>{html.escape(session_title)}</strong> et vous n'y êtes pas encore."
        ),
        button=("Rejoindre la session", session_url),
    )
    return await _send_email(to_email, subject, text_body, html_body)


async def send_join_request_received_email(
    to_email: str,
    org_name: str,
    applicant_name: str,
    sports_labels: list[str],
    message: str | None,
    review_url: str,
) -> bool:
    """Notifie le staff d'un club/coach qu'une nouvelle demande d'adhésion mobile a été reçue."""
    subject = f"Nouvelle demande d'adhésion pour {org_name} — Videolog"
    sports_str = ", ".join(sports_labels) if sports_labels else "Non précisés"
    msg_txt = f'\nMessage : "{message}"\n' if message else ""
    text_body = (
        f"Bonjour,\n\n"
        f"{applicant_name} demande à rejoindre {org_name} sur Videolog.\n"
        f"Sport(s) souhaité(s) : {sports_str}.{msg_txt}\n"
        f"Consulter et traiter la demande : {review_url}\n"
    )
    content = paragraph(
        f"<strong>{html.escape(applicant_name)}</strong> souhaite rejoindre <strong>{html.escape(org_name)}</strong>."
    ) + paragraph(f'<span style="color:{MUTED};">Sport(s) souhaité(s) :</span> {html.escape(sports_str)}')
    html_body = render(
        title="Nouvelle demande d'adhésion",
        preview=f"{applicant_name} souhaite rejoindre {org_name}.",
        content_html=content + (quote(message) if message else ""),
        button=("Voir la demande", review_url),
    )
    return await _send_email(to_email, subject, text_body, html_body)


async def send_join_request_decision_email(
    to_email: str,
    org_name: str,
    approved: bool,
    decision_note: str | None,
) -> bool:
    """Notifie l'athlète mobile de l'acceptation ou du refus de sa demande d'adhésion."""
    status_word = "acceptée" if approved else "refusée"
    subject = f"Votre demande d'adhésion à {org_name} a été {status_word} — Videolog"
    note_txt = f'\nMessage du club/coach : "{decision_note}"\n' if decision_note else ""
    next_step = (
        "Ouvrez l'application Videolog sur votre téléphone : votre espace est prêt."
        if approved
        else "Vous pouvez envoyer une demande à une autre organisation depuis l'application Videolog."
    )
    text_body = (
        f"Bonjour,\n\n"
        f"Votre demande d'adhésion à {org_name} sur Videolog a été {status_word}.{note_txt}\n"
        f"{next_step}\n"
    )
    content = paragraph(
        f"Votre demande pour rejoindre <strong>{html.escape(org_name)}</strong> a été <strong>{status_word}</strong>."
    )
    if decision_note:
        content += quote(decision_note, OK if approved else MUTED)
    html_body = render(
        title="Bienvenue !" if approved else "Demande d'adhésion refusée",
        preview=f"Votre demande à {org_name} a été {status_word}.",
        content_html=content + paragraph(html.escape(next_step)),
    )
    return await _send_email(to_email, subject, text_body, html_body)


async def send_password_reset_email(to_email: str, reset_url: str) -> bool:
    """E-mail « mot de passe oublié », envoyé par notre SMTP plutôt que par Firebase."""
    subject = "Choisissez un nouveau mot de passe — Videolog"
    text_body = (
        "Bonjour,\n\n"
        "Pour choisir un nouveau mot de passe Videolog, ouvrez ce lien (valable 1 heure) :\n"
        f"{reset_url}\n\n"
        "Vous n'avez rien demandé ? Ignorez ce message, votre mot de passe ne change pas.\n"
    )
    html_body = render(
        title="Choisissez un nouveau mot de passe",
        preview="Un lien pour changer votre mot de passe VideoLog.",
        content_html=paragraph("Vous avez demandé à changer le mot de passe de votre compte VideoLog."),
        button=("Choisir mon mot de passe", reset_url),
        footer="Ce lien est valable 1 heure. Vous n'avez rien demandé ? Ignorez ce message.",
    )
    return await _send_email(to_email, subject, text_body, html_body)


async def send_verification_email(to_email: str, verify_url: str) -> bool:
    """E-mail de confirmation d'adresse, envoyé par notre SMTP (domaine videolog.app) plutôt que par Firebase."""
    subject = "Confirmez votre adresse e-mail — Videolog"
    text_body = (
        "Bonjour,\n\n"
        "Confirmez votre adresse e-mail pour activer votre compte Videolog :\n"
        f"{verify_url}\n\n"
        "Si vous n'avez pas créé de compte, ignorez ce message.\n"
    )
    html_body = render(
        title="Confirmez votre adresse e-mail",
        preview="Un clic pour activer votre compte VideoLog.",
        content_html=paragraph("Encore une étape pour activer votre compte VideoLog."),
        button=("Confirmer mon adresse", verify_url),
        footer="Vous n'avez pas créé de compte ? Ignorez ce message.",
    )
    return await _send_email(to_email, subject, text_body, html_body)
