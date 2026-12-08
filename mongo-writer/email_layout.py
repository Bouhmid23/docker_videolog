"""Mise en page commune des e-mails, aux couleurs du portail.

Les messageries ne lisent qu'un HTML simple : des tableaux et des styles en ligne.
La balise <style> ne sert qu'à l'adaptation au téléphone ; sans elle, le mail reste lisible.
"""
from datetime import date
import html
import os

HOME_URL = os.environ.get("EMAIL_HOME_URL", "https://portal.videolog.app/")
LOGO_URL = os.environ.get("EMAIL_LOGO_URL", "https://portal.videolog.app/logo.png")

BG = "#090b0e"
PANEL = "#151a21"
LINE = "#232b35"
TEXT = "#eef2f6"
MUTED = "#98a3b0"
CYAN = "#18abf8"
OK = "#3ddc97"
FONT = "Montserrat, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif"


def paragraph(inner_html: str) -> str:
    """Un paragraphe. `inner_html` doit déjà être échappé."""
    return f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{TEXT};">{inner_html}</p>'


def quote(text: str, color: str = CYAN) -> str:
    """Le message d'une personne, mis à part."""
    body = html.escape(text).replace("\n", "<br>")
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 16px;">'
        f'<tr><td style="background:{BG};border-left:4px solid {color};border-radius:6px;padding:14px 16px;'
        f'font-size:15px;line-height:1.6;color:{TEXT};">{body}</td></tr></table>'
    )


def render(
    *,
    title: str,
    preview: str,
    content_html: str,
    button: tuple[str, str] | None = None,
    note: str | None = None,
    footer: str | None = None,
) -> str:
    """Le mail complet. `title`, `preview`, `note`, `footer` et le bouton sont échappés ici.

    `preview` est le texte que la messagerie montre à côté du sujet.
    """
    button_html = ""
    link_html = ""
    if button:
        label, url = html.escape(button[0]), html.escape(button[1], quote=True)
        button_html = (
            '<table role="presentation" class="btn" align="center" cellpadding="0" cellspacing="0" style="margin:8px auto 20px;">'
            f'<tr><td align="center" bgcolor="{CYAN}" style="border-radius:8px;">'
            f'<a href="{url}" style="display:inline-block;padding:14px 28px;font-size:15px;font-weight:700;'
            f'color:{BG};text-decoration:none;">{label}</a></td></tr></table>'
        )
        link_html = (
            f'<p style="margin:0 0 4px;font-size:12px;line-height:1.5;color:{MUTED};">'
            "Le bouton ne marche pas ? Copiez ce lien dans votre navigateur :</p>"
            f'<p style="margin:0;font-size:12px;line-height:1.5;word-break:break-all;">'
            f'<a href="{url}" style="color:{CYAN};">{url}</a></p>'
        )
    note_html = (
        f'<p style="margin:0 0 16px;font-size:13px;line-height:1.6;color:{MUTED};">{html.escape(note)}</p>'
        if note
        else ""
    )
    footer_text = f"{html.escape(footer)}<br>" if footer else ""

    home_link = f'<a href="{html.escape(HOME_URL, quote=True)}" style="color:{CYAN};text-decoration:none;">VideoLog</a>'

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<meta name="supported-color-schemes" content="dark">
<title>{html.escape(title)}</title>
<style>
  @media only screen and (max-width: 600px) {{
    .outer {{ padding: 12px 8px !important; }}
    .card {{ padding: 24px 18px !important; }}
    .title {{ font-size: 20px !important; }}
    .btn {{ width: 100% !important; }}
    .btn a {{ display: block !important; }}
  }}
</style>
</head>
<body style="margin:0;padding:0;background:{BG};font-family:{FONT};">
<div style="display:none;max-height:0;overflow:hidden;">{html.escape(preview)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{BG}">
<tr><td align="center" class="outer" style="padding:32px 16px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;">
    <tr><td style="padding:0 4px 18px;">
      <a href="{html.escape(HOME_URL, quote=True)}" style="text-decoration:none;">
      <img src="{html.escape(LOGO_URL, quote=True)}" width="38" height="30" alt="" style="vertical-align:middle;border:0;">
      <span style="vertical-align:middle;margin-left:8px;font-size:19px;font-weight:800;letter-spacing:1px;color:{TEXT};">VIDEOLOG</span>
      </a>
    </td></tr>
    <tr><td class="card" bgcolor="{PANEL}" style="background:{PANEL};border:1px solid {LINE};border-top:3px solid {CYAN};border-radius:12px;padding:32px;">
      <h1 class="title" style="margin:0 0 18px;font-size:23px;line-height:1.35;color:{TEXT};">{html.escape(title)}</h1>
      {content_html}
      {button_html}
      {note_html}
      {link_html}
    </td></tr>
    <tr><td align="center" style="padding:18px 4px 0;font-size:12px;line-height:1.6;color:{MUTED};text-align:center;">
      {footer_text}{home_link} · message automatique, merci de ne pas y répondre.<br>© {date.today().year} {home_link}. Tous droits réservés.
    </td></tr>
  </table>
</td></tr>
</table>
</body>
</html>"""
