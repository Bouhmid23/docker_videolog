"""Pages web publiques Store-ready (waykoo.app) : /privacy, /terms et /delete-account en FR et EN."""
from __future__ import annotations

from datetime import UTC, datetime
import hashlib
from html import escape
import logging
import os
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

import db as db_mod
from rate_limit import enforce_rate_limit, get_client_ip

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-legal-web"])

_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_WEB_LOGO_PATH = _WEB_DIR / "waykoo-logo.png"
_ALLOWED_AUTH_TYPES = {"google", "apple", "waykoo_guest", "other"}


def _delete_request_rate_limit() -> int:
    try:
        return int(os.environ.get("RATE_LIMIT_DELETE_REQUEST_PER_MIN", "3"))
    except (TypeError, ValueError):
        return 3


def _resolve_lang(request: Request) -> str:
    q_lang = (request.query_params.get("lang") or "").strip().lower()
    if q_lang.startswith("en"):
        return "en"
    if q_lang.startswith("fr"):
        return "fr"
    accept = (request.headers.get("accept-language") or "").strip().lower()
    for part in accept.split(","):
        tag = part.split(";", 1)[0].strip()
        if tag.startswith("en"):
            return "en"
        if tag.startswith("fr"):
            return "fr"
    return "fr"


def _render_legal_shell(
    *,
    active_page: str,
    lang: str,
    title_fr: str,
    title_en: str,
    body_fr: str,
    body_en: str,
) -> str:
    page_title = title_en if lang == "en" else title_fr
    fr_active = "is-active" if lang == "fr" else ""
    en_active = "is-active" if lang == "en" else ""
    nav_privacy = "is-current" if active_page == "privacy" else ""
    nav_terms = "is-current" if active_page == "terms" else ""
    nav_delete = "is-current" if active_page == "delete" else ""

    return f"""<!DOCTYPE html>
<html lang="{escape(lang)}" data-lang="{escape(lang)}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="theme-color" content="#0B1220" />
  <title>{escape(page_title)} — Waykoo</title>
  <link rel="icon" type="image/png" href="/assets/waykoo-logo.png" />
  <style>
    :root {{
      --wk-ink: #0B1220;
      --wk-surface-low: #111A2B;
      --wk-surface: #152033;
      --wk-surface-elevated: #1C2940;
      --wk-hairline: #26344B;
      --wk-outline: #364866;
      --wk-accent: #F97316;
      --wk-accent-deep: #EA580C;
      --wk-accent-soft: #3A2216;
      --wk-on-accent-soft: #FDBA74;
      --wk-text: #F7F9FB;
      --wk-text-muted: #94A3B8;
      --wk-text-dim: #64748B;
      --wk-ok: #10B981;
      --wk-ok-soft: rgba(16, 185, 129, 0.14);
      --wk-danger: #EF4444;
      --wk-danger-soft: #3B1519;
      --wk-on-danger-soft: #FCA5A5;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      min-height: 100%;
      background: var(--wk-ink);
      color: var(--wk-text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      font-size: 15px;
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
    }}
    a {{ color: var(--wk-on-accent-soft); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .topbar {{
      position: sticky;
      top: 0;
      z-index: 10;
      background: rgba(11, 18, 32, 0.96);
      border-bottom: 1px solid var(--wk-hairline);
    }}
    .topbar-inner {{
      max-width: 920px;
      margin: 0 auto;
      padding: 14px 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    .brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      color: var(--wk-text);
      letter-spacing: 0.02em;
    }}
    .brand:hover {{ text-decoration: none; }}
    .brand img {{ height: 28px; width: auto; display: block; }}
    .nav-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }}
    .nav-link {{
      display: inline-block;
      padding: 7px 12px;
      border-radius: 6px;
      border: 1px solid transparent;
      color: var(--wk-text-muted);
      font-size: 13px;
      font-weight: 500;
    }}
    .nav-link:hover {{
      color: var(--wk-text);
      background: var(--wk-surface);
      text-decoration: none;
    }}
    .nav-link.is-current {{
      color: var(--wk-text);
      background: var(--wk-surface);
      border-color: var(--wk-outline);
    }}
    .lang-switch {{
      display: inline-flex;
      border: 1px solid var(--wk-hairline);
      border-radius: 6px;
      overflow: hidden;
      background: var(--wk-surface-low);
    }}
    .lang-btn {{
      padding: 6px 11px;
      font-size: 12px;
      font-weight: 600;
      color: var(--wk-text-muted);
      background: transparent;
      border: 0;
      cursor: pointer;
      text-decoration: none;
    }}
    .lang-btn:hover {{ color: var(--wk-text); text-decoration: none; }}
    .lang-btn.is-active {{
      background: var(--wk-accent);
      color: #0B1220;
    }}
    main {{
      max-width: 920px;
      margin: 0 auto;
      padding: 32px 20px 64px;
    }}
    .card {{
      background: var(--wk-surface);
      border: 1px solid var(--wk-hairline);
      border-radius: 10px;
      padding: 28px;
      margin-bottom: 20px;
    }}
    .eyebrow {{
      display: inline-block;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--wk-on-accent-soft);
      background: var(--wk-accent-soft);
      border: 1px solid rgba(249, 115, 22, 0.35);
      padding: 3px 9px;
      border-radius: 4px;
      margin-bottom: 12px;
    }}
    h1 {{
      font-size: 26px;
      line-height: 1.25;
      margin-bottom: 8px;
      color: var(--wk-text);
    }}
    .updated {{
      font-size: 13px;
      color: var(--wk-text-dim);
      margin-bottom: 22px;
    }}
    h2 {{
      font-size: 17px;
      color: var(--wk-text);
      margin: 22px 0 8px;
      padding-top: 16px;
      border-top: 1px solid var(--wk-hairline);
    }}
    h2:first-of-type {{ border-top: 0; padding-top: 4px; }}
    p {{ color: var(--wk-text-muted); margin-bottom: 12px; }}
    ul, ol {{
      margin: 8px 0 14px 20px;
      color: var(--wk-text-muted);
    }}
    li {{ margin-bottom: 6px; }}
    strong {{ color: var(--wk-text); font-weight: 600; }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 13px;
      color: var(--wk-on-accent-soft);
      background: var(--wk-surface-low);
      padding: 2px 6px;
      border-radius: 4px;
      border: 1px solid var(--wk-hairline);
    }}
    .data-table {{
      width: 100%;
      border-collapse: collapse;
      margin: 14px 0;
      font-size: 14px;
    }}
    .data-table th, .data-table td {{
      text-align: left;
      padding: 10px 12px;
      border: 1px solid var(--wk-hairline);
      vertical-align: top;
    }}
    .data-table th {{
      background: var(--wk-surface-low);
      color: var(--wk-text);
      font-weight: 600;
    }}
    .data-table td {{ color: var(--wk-text-muted); }}
    .alert-box {{
      padding: 14px 16px;
      border-radius: 8px;
      margin-bottom: 18px;
      font-size: 14px;
    }}
    .alert-ok {{
      background: var(--wk-ok-soft);
      border: 1px solid var(--wk-ok);
      color: var(--wk-text);
    }}
    .alert-err {{
      background: var(--wk-danger-soft);
      border: 1px solid var(--wk-danger);
      color: var(--wk-on-danger-soft);
    }}
    .form-grid {{
      display: grid;
      gap: 14px;
      margin-top: 14px;
    }}
    label.field-label {{
      display: block;
      font-size: 13px;
      font-weight: 600;
      color: var(--wk-text);
      margin-bottom: 5px;
    }}
    input[type="text"], input[type="email"], select, textarea {{
      width: 100%;
      padding: 10px 12px;
      background: var(--wk-surface-low);
      border: 1px solid var(--wk-outline);
      border-radius: 6px;
      color: var(--wk-text);
      font-size: 14px;
      font-family: inherit;
    }}
    input:focus, select:focus, textarea:focus {{
      outline: none;
      border-color: var(--wk-accent);
    }}
    .checkbox-row {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      font-size: 13px;
      color: var(--wk-text-muted);
    }}
    .checkbox-row input {{ margin-top: 3px; }}
    .btn-primary {{
      display: inline-block;
      padding: 11px 18px;
      background: var(--wk-accent);
      color: #0B1220;
      font-size: 14px;
      font-weight: 700;
      border: 0;
      border-radius: 6px;
      cursor: pointer;
    }}
    .btn-primary:hover {{ background: var(--wk-accent-deep); color: #FFFFFF; }}
    .btn-danger {{
      display: inline-block;
      padding: 11px 18px;
      background: var(--wk-danger);
      color: #FFFFFF;
      font-size: 14px;
      font-weight: 600;
      border: 0;
      border-radius: 6px;
      cursor: pointer;
    }}
    .hp-field {{ position: absolute; left: -9999px; opacity: 0; pointer-events: none; }}
    [data-lang="fr"] .lang-en {{ display: none; }}
    [data-lang="en"] .lang-fr {{ display: none; }}
    footer {{
      max-width: 920px;
      margin: 0 auto;
      padding: 20px;
      border-top: 1px solid var(--wk-hairline);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 12px;
      font-size: 13px;
      color: var(--wk-text-dim);
    }}
    @media (max-width: 600px) {{
      .card {{ padding: 20px 16px; }}
      h1 {{ font-size: 22px; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="/privacy?lang={escape(lang)}">
        <img src="/assets/waykoo-logo.png" alt="Waykoo" />
        <span>WAYKOO</span>
      </a>
      <nav class="nav-row" aria-label="Legal navigation">
        <a class="nav-link {nav_privacy}" href="/privacy?lang={escape(lang)}">
          <span class="lang-fr">Confidentialité</span><span class="lang-en">Privacy</span>
        </a>
        <a class="nav-link {nav_terms}" href="/terms?lang={escape(lang)}">
          <span class="lang-fr">Conditions</span><span class="lang-en">Terms</span>
        </a>
        <a class="nav-link {nav_delete}" href="/delete-account?lang={escape(lang)}">
          <span class="lang-fr">Supprimer mon compte</span><span class="lang-en">Delete Account</span>
        </a>
        <div class="lang-switch" role="group" aria-label="Language selector">
          <a class="lang-btn {fr_active}" href="?lang=fr" data-set-lang="fr">FR</a>
          <a class="lang-btn {en_active}" href="?lang=en" data-set-lang="en">EN</a>
        </div>
      </nav>
    </div>
  </header>

  <main>
    <section class="lang-fr" lang="fr">
      {body_fr}
    </section>
    <section class="lang-en" lang="en">
      {body_en}
    </section>
  </main>

  <footer>
    <span>Waykoo — Opkode Labs</span>
    <span>
      <a href="/privacy?lang={escape(lang)}">Privacy</a> ·
      <a href="/terms?lang={escape(lang)}">Terms</a> ·
      <a href="/delete-account?lang={escape(lang)}">Delete Account</a> ·
      <a href="mailto:support@waykoo.app">support@waykoo.app</a>
    </span>
  </footer>

  <script>
    (function () {{
      var buttons = document.querySelectorAll('[data-set-lang]');
      function setLang(next) {{
        document.documentElement.setAttribute('lang', next);
        document.documentElement.setAttribute('data-lang', next);
        for (var i = 0; i < buttons.length; i++) {{
          var b = buttons[i];
          if (b.getAttribute('data-set-lang') === next) b.classList.add('is-active');
          else b.classList.remove('is-active');
        }}
        try {{
          var url = new URL(window.location.href);
          url.searchParams.set('lang', next);
          window.history.replaceState({{}}, '', url.toString());
        }} catch (_) {{}}
      }}
      for (var i = 0; i < buttons.length; i++) {{
        buttons[i].addEventListener('click', function (ev) {{
          ev.preventDefault();
          setLang(this.getAttribute('data-set-lang'));
        }});
      }}
    }})();
  </script>
</body>
</html>"""


@router.get("/assets/waykoo-logo.png", include_in_schema=False)
async def get_root_waykoo_logo():
    if not _WEB_LOGO_PATH.is_file():
        raise HTTPException(status_code=404, detail="Logo introuvable.")
    return FileResponse(
        path=str(_WEB_LOGO_PATH),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/privacy", response_class=HTMLResponse)
async def get_privacy_policy_page(request: Request):
    """Politique de confidentialité Waykoo en français et en anglais (Google Play & Apple App Store)."""
    lang = _resolve_lang(request)
    body_fr = """
    <article class="card">
      <span class="eyebrow">Confidentialité &amp; RGPD</span>
      <h1>Politique de confidentialité Waykoo</h1>
      <p class="updated">Dernière mise à jour : décembre 2026 — Applicable à l'application mobile Waykoo (Android &amp; iOS) et aux services api.waykoo.app / track.waykoo.app.</p>

      <h2>1. Responsable du traitement</h2>
      <p>Waykoo est édité par <strong>Opkode Labs</strong>. Pour toute question relative à vos données personnelles ou à l'exercice de vos droits, contactez-nous à <a href="mailto:privacy@waykoo.app">privacy@waykoo.app</a> ou <a href="mailto:support@waykoo.app">support@waykoo.app</a>.</p>

      <h2>2. Données collectées et finalités</h2>
      <ul>
        <li><strong>Profil pilote</strong> : pseudonyme choisi, modèle(s) de véhicule enregistré(s) dans votre garage, langue d'affichage, et en cas de connexion Google ou Apple, identifiant d'authentification, adresse e-mail et photo de profil éventuelle.</li>
        <li><strong>Localisation GPS en convoi (premier plan et arrière-plan)</strong> : lorsque vous rejoignez un salon de convoi actif, Waykoo transmet votre position, cap, altitude et vitesse aux membres de votre convoi (via 4G/5G LiveKit ou relais local LoRa Mesh) afin d'assurer la cohésion du groupe, la navigation hors-piste et l'assistance en cas d'alerte SOS. La collecte s'arrête dès que vous quittez le convoi ou que le salon est clôturé.</li>
        <li><strong>Audio intercom et messages rapides (Quick-Pings)</strong> : flux vocal WebRTC temps réel chiffré en transit via LiveKit (non enregistré sur nos serveurs) et messages tactiques courts échangés au sein du salon.</li>
        <li><strong>Alertes SOS et détection de choc</strong> : l'accéléromètre est analysé localement sur l'appareil. Une valeur d'impact (force G) et la position associée ne sont transmises au serveur qu'en cas de déclenchement effectif d'une alerte SOS non annulée.</li>
        <li><strong>Notifications push</strong> : jeton Firebase Cloud Messaging (FCM) utilisé uniquement pour délivrer les alertes critiques du convoi (SOS, danger signalé, clôture d'expédition).</li>
        <li><strong>Cartes hors-ligne</strong> : le téléchargement des cartes pays PMTiles s'effectue directement depuis notre serveur de cartes sans traçage publicitaire ni transmission de votre position à des fournisseurs tiers.</li>
      </ul>

      <h2>3. Partage des données et suivi Live Track</h2>
      <p>Waykoo ne vend aucune donnée personnelle et n'intègre aucun SDK publicitaire. Vos positions et alertes ne sont visibles que par les participants du salon que vous avez rejoint. Si le Leader ou un membre autorisé génère un lien public <strong>Live Track</strong> (<code>track.waykoo.app/live/...</code>), seules les informations opérationnelles du convoi (pseudonyme affiché, véhicule, position en cours et statut SOS) sont consultables via ce lien, sans adresse e-mail ni identifiant technique Google/Apple.</p>

      <h2>4. Durées de conservation</h2>
      <ul>
        <li><strong>Positions GPS brutes</strong> : aucun point brut de plus de <strong>90 jours</strong> n'est conservé dans l'export personnel du pilote.</li>
        <li><strong>Historique de convoi</strong> : les résumés d'expédition (tracé, checklist, repères, statistiques agrégées) restent accessibles aux participants jusqu'à suppression de leur compte.</li>
        <li><strong>Liens Live Track</strong> : révoqués lors de la suppression du compte du créateur ou à l'expiration du lien.</li>
      </ul>

      <h2>5. Vos droits : export JSON et suppression immédiate</h2>
      <ul>
        <li><strong>Portabilité / Export</strong> : vous pouvez télécharger l'intégralité de vos données personnelles au format JSON directement depuis l'application (endpoint authentifié <code>GET /v1/pilot/export</code>).</li>
        <li><strong>Suppression de compte</strong> : vous pouvez supprimer définitivement votre compte et vos données personnelles à tout moment depuis l'application (<code>DELETE /v1/pilot/account</code>) ou depuis notre page dédiée <a href="/delete-account?lang=fr">waykoo.app/delete-account</a>.</li>
      </ul>
    </article>
    """
    body_en = """
    <article class="card">
      <span class="eyebrow">Privacy &amp; Data Safety</span>
      <h1>Waykoo Privacy Policy</h1>
      <p class="updated">Last updated: December 2026 — Applies to the Waykoo mobile app (Android &amp; iOS) and api.waykoo.app / track.waykoo.app services.</p>

      <h2>1. Data Controller</h2>
      <p>Waykoo is operated by <strong>Opkode Labs</strong>. For any privacy inquiry or data rights request, please contact <a href="mailto:privacy@waykoo.app">privacy@waykoo.app</a> or <a href="mailto:support@waykoo.app">support@waykoo.app</a>.</p>

      <h2>2. Data We Collect and Why</h2>
      <ul>
        <li><strong>Pilot Profile</strong>: chosen display name, garage vehicle model(s), preferred UI language, and when signing in with Google or Apple, your authentication identifier, email address, and optional profile picture.</li>
        <li><strong>Convoy GPS Location (Foreground &amp; Background)</strong>: while you participate in an active convoy room, Waykoo shares your coordinates, heading, altitude, and speed with your convoy teammates (over 4G/5G LiveKit or local LoRa Mesh relay) for group cohesion, off-road navigation, and SOS assistance. Location streaming stops as soon as you leave the convoy or the room ends.</li>
        <li><strong>Voice Intercom &amp; Quick-Pings</strong>: real-time encrypted WebRTC voice audio via LiveKit (never recorded on our servers) and 1-tap tactical status messages within your convoy room.</li>
        <li><strong>SOS Alerts &amp; Crash Detection</strong>: accelerometer readings are processed locally on your device. Impact G-force and coordinates are sent to the server only when an SOS alert is actually triggered.</li>
        <li><strong>Push Notifications</strong>: Firebase Cloud Messaging (FCM) token used strictly to deliver critical convoy alerts (SOS, reported hazards, expedition closure).</li>
        <li><strong>Offline Maps</strong>: country PMTiles packages are downloaded directly from our map server with zero ad tracking and zero location sharing with external tile providers.</li>
      </ul>

      <h2>3. Data Sharing and Public Live Track</h2>
      <p>Waykoo never sells personal data and contains zero advertising SDKs. Your telemetry is shared only with members of your convoy room. When an authorized pilot generates a <strong>Live Track</strong> link (<code>track.waykoo.app/live/...</code>), only operational convoy data (display nickname, vehicle label, live position, and SOS state) is shown—never your email address or raw Google/Apple account identifiers.</p>

      <h2>4. Data Retention</h2>
      <ul>
        <li><strong>Raw GPS Positions</strong>: no raw GPS position older than <strong>90 days</strong> is included in personal data exports.</li>
        <li><strong>Convoy History</strong>: expedition summaries (planned route, checklist, pinpoints, aggregate distance/speed stats) remain available to participants until account deletion.</li>
        <li><strong>Live Track Links</strong>: automatically expire after the expedition and are immediately revoked if the creator deletes their account.</li>
      </ul>

      <h2>5. Your Rights: Self-Service Export and Account Deletion</h2>
      <ul>
        <li><strong>Data Export</strong>: export your personal data in machine-readable JSON at any time from the mobile app (authenticated <code>GET /v1/pilot/export</code>).</li>
        <li><strong>Account Deletion</strong>: permanently delete your account and personal data directly inside the app (<code>DELETE /v1/pilot/account</code>) or via our web portal at <a href="/delete-account?lang=en">waykoo.app/delete-account</a>.</li>
      </ul>
    </article>
    """
    return HTMLResponse(
        content=_render_legal_shell(
            active_page="privacy",
            lang=lang,
            title_fr="Politique de confidentialité",
            title_en="Privacy Policy",
            body_fr=body_fr,
            body_en=body_en,
        )
    )


@router.get("/terms", response_class=HTMLResponse)
async def get_terms_of_use_page(request: Request):
    """Conditions Générales d'Utilisation Waykoo en français et en anglais."""
    lang = _resolve_lang(request)
    body_fr = """
    <article class="card">
      <span class="eyebrow">Conditions d'utilisation</span>
      <h1>Conditions Générales d'Utilisation Waykoo</h1>
      <p class="updated">Dernière mise à jour : décembre 2026.</p>

      <h2>1. Objet du service</h2>
      <p>Waykoo fournit une application mobile d'aide à la coordination de convois routiers, tout-terrain et raids (suivi GPS de groupe, intercom vocal LiveKit, messages tactiques rapides, checklists partagées, cartes hors-ligne PMTiles et suivi web Live Track).</p>

      <h2>2. Sécurité routière et responsabilité du conducteur</h2>
      <p><strong>Avertissement critique :</strong> le conducteur demeure en toutes circonstances seul responsable de la maîtrise de son véhicule, du respect du Code de la route et de la sécurité de ses passagers. Toute manipulation de l'interface (saisie de code, planification d'itinéraire, checklist) doit être effectuée à l'arrêt ou par un copilote.</p>
      <p>Les fonctions <strong>SOS</strong>, <strong>détection de choc</strong>, <strong>relais LoRa Mesh</strong> et <strong>navigation hors-piste</strong> constituent des outils d'entraide entre membres du convoi soumis à la couverture réseau, satellite GPS et radio disponible. Elles <strong>ne remplacent en aucun cas les services officiels de secours d'urgence</strong> (112, protection civile, balise satellite certifiée).</p>

      <h2>3. Compte pilote et codes d'accès</h2>
      <p>Vous pouvez utiliser Waykoo en mode invité ou via un compte Google / Apple. Vous êtes responsable de la confidentialité des codes de salon à 6 caractères, des QR Codes d'invitation et des liens publics Live Track que vous partagez.</p>

      <h2>4. Cartographie et données OpenStreetMap</h2>
      <p>Les fonds cartographiques hors-ligne, index de lieux et calculs d'itinéraires s'appuient sur les données ouvertes <strong>OpenStreetMap</strong> (<code>© OpenStreetMap contributors, ODbL</code>). Les pistes désertiques ou montagneuses pouvant évoluer rapidement, les tracés affichés sont fournis à titre indicatif sans garantie de praticabilité.</p>

      <h2>5. Résiliation et suppression de compte</h2>
      <p>Vous pouvez cesser d'utiliser Waykoo et supprimer votre compte à tout moment depuis l'application ou via <a href="/delete-account?lang=fr">waykoo.app/delete-account</a>. Opkode Labs se réserve le droit de suspendre tout accès abusif portant atteinte à la sécurité ou à la disponibilité de l'infrastructure.</p>

      <h2>6. Contact</h2>
      <p>Assistance technique et juridique : <a href="mailto:support@waykoo.app">support@waykoo.app</a>.</p>
    </article>
    """
    body_en = """
    <article class="card">
      <span class="eyebrow">Terms of Service</span>
      <h1>Waykoo Terms of Use</h1>
      <p class="updated">Last updated: December 2026.</p>

      <h2>1. Scope of Service</h2>
      <p>Waykoo provides a mobile convoy coordination platform for road trips, overlanding, and off-road raids (group GPS tracking, LiveKit voice intercom, 1-tap tactical pings, collaborative equipment checklists, offline PMTiles maps, and public Live Track pages).</p>

      <h2>2. Driving Safety &amp; Emergency Disclaimer</h2>
      <p><strong>Safety Notice:</strong> The vehicle operator remains solely responsible at all times for safe driving, compliance with traffic regulations, and terrain assessment. Interactive tasks (entering room codes, editing routes, managing checklists) must only be performed while stationary or by a passenger/co-driver.</p>
      <p><strong>SOS alerts</strong>, <strong>automatic crash detection</strong>, <strong>LoRa Mesh relay</strong>, and <strong>off-road bearings</strong> are peer-to-peer convoy assistance features dependent on cellular, GPS, and radio conditions. They <strong>do not replace official emergency services</strong> (112 / 911 / search-and-rescue or certified satellite PLB/SOS beacons).</p>

      <h2>3. Accounts &amp; Room Sharing</h2>
      <p>You may access Waykoo as a guest pilot or sign in with Google or Apple. You are responsible for controlling who receives your 6-character convoy access codes, QR invitations, and public Live Track URLs.</p>

      <h2>4. Maps &amp; OpenStreetMap Attribution</h2>
      <p>Offline country maps, local place indexes, and routing services use data from <strong>OpenStreetMap</strong> (<code>© OpenStreetMap contributors, ODbL</code>). Off-road tracks, desert pistes, and mountain passes change seasonally; routes and POIs are provided "as is" without warranty of passability.</p>

      <h2>5. Account Termination</h2>
      <p>You may stop using Waykoo and permanently delete your account at any time inside the app or at <a href="/delete-account?lang=en">waykoo.app/delete-account</a>. Opkode Labs may suspend abusive usage that threatens service availability or other users' safety.</p>

      <h2>6. Contact</h2>
      <p>Support &amp; legal inquiries: <a href="mailto:support@waykoo.app">support@waykoo.app</a>.</p>
    </article>
    """
    return HTMLResponse(
        content=_render_legal_shell(
            active_page="terms",
            lang=lang,
            title_fr="Conditions Générales d'Utilisation",
            title_en="Terms of Use",
            body_fr=body_fr,
            body_en=body_en,
        )
    )


def _build_delete_account_html(
    *,
    lang: str,
    reference_code: str | None = None,
    error_fr: str | None = None,
    error_en: str | None = None,
) -> str:
    banner_fr = ""
    banner_en = ""
    if reference_code:
        safe_ref = escape(reference_code)
        banner_fr = (
            f'<div class="alert-box alert-ok"><strong>Demande enregistrée.</strong> '
            f"Référence : <code>{safe_ref}</code>. Votre demande de suppression de compte Waykoo sera traitée sous 7 jours ouvrés maximum (une confirmation sera envoyée si une adresse e-mail a été fournie).</div>"
        )
        banner_en = (
            f'<div class="alert-box alert-ok"><strong>Deletion request recorded.</strong> '
            f"Reference: <code>{safe_ref}</code>. Your Waykoo account deletion request will be processed within 7 business days (confirmation will be sent if an email address was provided).</div>"
        )
    elif error_fr or error_en:
        banner_fr = f'<div class="alert-box alert-err">{escape(error_fr or "Veuillez vérifier les champs du formulaire.")}</div>'
        banner_en = f'<div class="alert-box alert-err">{escape(error_en or "Please check the required form fields.")}</div>'

    body_fr = f"""
    <article class="card">
      <span class="eyebrow">Suppression de compte &amp; données</span>
      <h1>Supprimer votre compte Waykoo</h1>
      <p class="updated">Procédure officielle conforme Google Play &amp; Apple App Store — suppression immédiate dans l'application ou demande web sans réinstaller l'application.</p>
      {banner_fr}

      <h2>Option 1 — Suppression immédiate depuis l'application mobile (recommandé)</h2>
      <ol>
        <li>Ouvrez l'application <strong>Waykoo</strong> sur Android ou iOS.</li>
        <li>Accédez à <strong>Profil / Paramètres</strong> puis appuyez sur <strong>Supprimer mon compte</strong>.</li>
        <li>Confirmez l'action : l'application appelle <code>DELETE /v1/pilot/account</code> et purge immédiatement votre profil serveur ainsi que vos données locales.</li>
      </ol>

      <h2>Données supprimées vs données anonymisées</h2>
      <table class="data-table">
        <thead>
          <tr>
            <th>Catégorie de données</th>
            <th>Traitement lors de la suppression</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Profil pilote, véhicules garage, lots matériel, langue &amp; lien Google/Apple</strong></td>
            <td>Supprimés immédiatement et définitivement de MongoDB (votre compte Google ou Apple externe n'est pas affecté).</td>
          </tr>
          <tr>
            <td><strong>Jeton push FCM &amp; sessions actives</strong></td>
            <td>Supprimés et révoqués immédiatement (<code>401</code> sur tout jeton antérieur).</td>
          </tr>
          <tr>
            <td><strong>Traces et positions GPS personnelles</strong></td>
            <td>Supprimées immédiatement de MongoDB et des flux Redis.</td>
          </tr>
          <tr>
            <td><strong>Liens publics Live Track créés par vous</strong></td>
            <td>Révoqués immédiatement (le lien public cesse d'être accessible).</td>
          </tr>
          <tr>
            <td><strong>Historique de convois partagés avec d'autres pilotes</strong></td>
            <td>Anonymisé sous le libellé générique <strong>« Pilote supprimé »</strong> (photo, modèle de véhicule et identifiant retirés) afin de ne pas corrompre le journal d'expédition des coéquipiers.</td>
          </tr>
        </tbody>
      </table>

      <h2>Option 2 — Formulaire web (si vous avez déjà désinstallé l'application)</h2>
      <p>Remplissez le formulaire ci-dessous pour demander la suppression complète de votre compte Waykoo sans réinstaller l'application :</p>
      <form method="post" action="/delete-account?lang=fr" class="form-grid">
        <div class="hp-field" aria-hidden="true">
          <label>Website <input type="text" name="website" tabindex="-1" autocomplete="off" /></label>
        </div>
        <div>
          <label class="field-label" for="id-fr">Adresse e-mail du compte ou pseudonyme pilote *</label>
          <input id="id-fr" type="text" name="identifier" required maxlength="120" placeholder="ex. pilote@domaine.com ou pseudo Waykoo" />
        </div>
        <div>
          <label class="field-label" for="auth-fr">Mode de connexion utilisé *</label>
          <select id="auth-fr" name="auth_type">
            <option value="google">Connexion avec Google</option>
            <option value="apple">Connexion avec Apple</option>
            <option value="waykoo_guest">Compte invité Waykoo</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="reason-fr">Précision facultative (ex. dernier code convoi pour un compte invité)</label>
          <textarea id="reason-fr" name="note" rows="2" maxlength="300" placeholder="Facultatif"></textarea>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" name="confirm" value="yes" required />
          <span>Je confirme demander la suppression définitive de mon compte Waykoo et des données personnelles associées.</span>
        </label>
        <div>
          <button type="submit" class="btn-danger">Envoyer la demande de suppression</button>
        </div>
      </form>
    </article>
    """

    body_en = f"""
    <article class="card">
      <span class="eyebrow">Account &amp; Data Deletion</span>
      <h1>Delete Your Waykoo Account</h1>
      <p class="updated">Official Google Play &amp; Apple App Store deletion portal — instant self-service deletion in the app or web request without reinstalling the app.</p>
      {banner_en}

      <h2>Option 1 — Instant Self-Service Deletion Inside the App (Recommended)</h2>
      <ol>
        <li>Open the <strong>Waykoo</strong> mobile app on Android or iOS.</li>
        <li>Go to <strong>Profile / Settings</strong> and tap <strong>Delete my account</strong>.</li>
        <li>Confirm deletion: the app calls <code>DELETE /v1/pilot/account</code> and immediately purges your server profile and local storage.</li>
      </ol>

      <h2>What Is Deleted vs. Anonymized</h2>
      <table class="data-table">
        <thead>
          <tr>
            <th>Data Category</th>
            <th>Deletion Action</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Pilot profile, garage vehicles, equipment packs, language &amp; Google/Apple link</strong></td>
            <td>Permanently deleted immediately from MongoDB (your external Google or Apple account itself is untouched).</td>
          </tr>
          <tr>
            <td><strong>FCM push token &amp; active sessions</strong></td>
            <td>Deleted and revoked immediately (previous bearer tokens become invalid).</td>
          </tr>
          <tr>
            <td><strong>Personal GPS tracks &amp; raw telemetry</strong></td>
            <td>Permanently deleted immediately from both MongoDB and Redis streams.</td>
          </tr>
          <tr>
            <td><strong>Public Live Track links created by you</strong></td>
            <td>Revoked immediately (public tracking URLs stop resolving).</td>
          </tr>
          <tr>
            <td><strong>Shared convoy history with other pilots</strong></td>
            <td>Anonymized to <strong>"Pilote supprimé"</strong> (avatar, vehicle name, and account ID removed) so teammates' trip logs remain intact without any personal data.</td>
          </tr>
        </tbody>
      </table>

      <h2>Option 2 — Web Deletion Request Form (If You Uninstalled the App)</h2>
      <p>Submit the form below to request complete deletion of your Waykoo account without reinstalling the mobile app:</p>
      <form method="post" action="/delete-account?lang=en" class="form-grid">
        <div class="hp-field" aria-hidden="true">
          <label>Website <input type="text" name="website" tabindex="-1" autocomplete="off" /></label>
        </div>
        <div>
          <label class="field-label" for="id-en">Account email address or pilot username *</label>
          <input id="id-en" type="text" name="identifier" required maxlength="120" placeholder="e.g. pilot@domain.com or Waykoo username" />
        </div>
        <div>
          <label class="field-label" for="auth-en">Sign-in method used *</label>
          <select id="auth-en" name="auth_type">
            <option value="google">Sign in with Google</option>
            <option value="apple">Sign in with Apple</option>
            <option value="waykoo_guest">Waykoo Guest Account</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="reason-en">Optional note (e.g. last convoy code for a guest profile)</label>
          <textarea id="reason-en" name="note" rows="2" maxlength="300" placeholder="Optional"></textarea>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" name="confirm" value="yes" required />
          <span>I confirm that I request permanent deletion of my Waykoo account and associated personal data.</span>
        </label>
        <div>
          <button type="submit" class="btn-danger">Submit Deletion Request</button>
        </div>
      </form>
    </article>
    """
    return _render_legal_shell(
        active_page="delete",
        lang=lang,
        title_fr="Suppression de compte",
        title_en="Delete Account",
        body_fr=body_fr,
        body_en=body_en,
    )


@router.get("/delete-account", response_class=HTMLResponse)
async def get_delete_account_page(request: Request):
    """Portail web bilingue FR/EN d'instructions et formulaire de suppression de compte pour Google Play & App Store."""
    lang = _resolve_lang(request)
    return HTMLResponse(content=_build_delete_account_html(lang=lang))


async def _parse_delete_request_payload(request: Request) -> dict[str, Any]:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            raw = await request.json()
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}
    body_bytes = await request.body()
    parsed_qs = parse_qs(body_bytes.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: (v[0] if v else "") for k, v in parsed_qs.items()}


@router.post("/delete-account")
@router.post("/v1/public/delete-account-request", include_in_schema=False)
async def submit_delete_account_request(request: Request):
    """Enregistre une demande web de suppression de compte (formulaire HTML ou JSON, limité à 3 req/min/IP)."""
    lang = _resolve_lang(request)
    wants_json = (
        "application/json" in (request.headers.get("accept") or "").lower()
        or "application/json" in (request.headers.get("content-type") or "").lower()
        or request.url.path.startswith("/v1/")
    )

    await enforce_rate_limit(
        request,
        "public_delete_request",
        get_client_ip(request),
        _delete_request_rate_limit(),
    )

    payload = await _parse_delete_request_payload(request)
    # Champ honeypot silencieux contre les robots spammeurs
    if str(payload.get("website") or "").strip():
        fake_ref = "WK-DEL-00000000"
        if wants_json:
            return JSONResponse(status_code=202, content={"accepted": True, "reference": fake_ref})
        return HTMLResponse(content=_build_delete_account_html(lang=lang, reference_code=fake_ref))

    identifier = str(payload.get("identifier") or payload.get("email") or "").strip()
    confirm_raw = payload.get("confirm")
    confirmed = confirm_raw in (True, "yes", "true", "on", "1")
    if len(identifier) < 2 or len(identifier) > 120 or not confirmed:
        if wants_json:
            raise HTTPException(
                status_code=422,
                detail="Un identifiant/email valide et la confirmation explicite (confirm=true) sont requis.",
            )
        return HTMLResponse(
            status_code=422,
            content=_build_delete_account_html(
                lang=lang,
                error_fr="Veuillez renseigner votre adresse e-mail ou pseudonyme et cocher la case de confirmation.",
                error_en="Please enter your account email or username and check the confirmation box.",
            ),
        )

    raw_auth = str(payload.get("auth_type") or "google").strip().lower()
    auth_type = raw_auth if raw_auth in _ALLOWED_AUTH_TYPES else "other"
    note = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(payload.get("note") or "").strip())[:300]

    now = datetime.now(UTC)
    ref_code = f"WK-DEL-{secrets.token_hex(4).upper()}"
    id_hash = hashlib.sha256(identifier.lower().encode("utf-8")).hexdigest()[:24]

    await db_mod.account_deletion_requests.insert_one(
        {
            "reference": ref_code,
            "identifier": identifier[:120],
            "identifier_hash": id_hash,
            "auth_type": auth_type,
            "note": note,
            "lang": lang,
            "status": "pending",
            "created_at": now,
        }
    )
    log.info("Web account deletion request recorded ref=%s id_hash=%s", ref_code, id_hash)

    webhook_url = (os.environ.get("DELETE_REQUEST_WEBHOOK_URL") or "").strip()
    if webhook_url:
        http_client = getattr(request.app.state, "http_client", None)
        alert_payload = {
            "event": "account_deletion_request",
            "reference": ref_code,
            "identifier_hash": id_hash,
            "auth_type": auth_type,
            "lang": lang,
            "created_at": now.isoformat(),
            "text": (
                f"[Waykoo RGPD] Nouvelle demande de suppression web ref={ref_code} "
                f"(auth={auth_type}, SLA 7j ouvrés)"
            ),
        }
        try:
            if http_client is not None:
                await http_client.post(webhook_url, json=alert_payload, timeout=4.0)
        except Exception as exc:
            log.warning("Delete-request admin webhook notification failed: %s", exc)

    if wants_json:
        return JSONResponse(
            status_code=201,
            content={
                "accepted": True,
                "reference": ref_code,
                "status": "pending",
            },
        )
    return HTMLResponse(
        status_code=200,
        content=_build_delete_account_html(lang=lang, reference_code=ref_code),
    )
