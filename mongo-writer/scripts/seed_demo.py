"""Données fictives pour voir le rendu du portail sur un compte de test.

Usage (dans le conteneur de l'API) :
    python - <email-du-coach> [clean] [org=<nom ou identifiant>] < scripts/seed_demo.py

Sans `org=`, la première organisation où le compte est owner/admin/coach est utilisée.
Le nettoyage (`clean`, et avant chaque remplissage) ne touche que l'organisation visée.

Tout ce qui est créé porte `seed: True` : `clean` supprime uniquement ces documents.
Les athlètes fictifs ont des adresses @example.invalid et aucun accès réel.
"""
import asyncio
import math
import re
import random
import sys
import uuid
from datetime import UTC, date, datetime, timedelta

sys.path.insert(0, "/app")
import db as db_mod  # noqa: E402
from services.metrics import compute_activity_metrics  # noqa: E402
from services.pmc import recompute_pmc  # noqa: E402
from services.workout_estimator import estimate_workout  # noqa: E402
from services.zones import resolve_thresholds_for_date  # noqa: E402

EMAIL = sys.argv[1] if len(sys.argv) > 1 else ""
CLEAN = "clean" in sys.argv[2:]
ORG_ARG = next((a[4:] for a in sys.argv[2:] if a.startswith("org=")), "")
random.seed(42)
NOW = datetime.now(UTC)
TODAY = NOW.date()

ATHLETES = [
    ("Léa", "Martin", "course à pied"),
    ("Hugo", "Bernard", "cyclisme"),
    ("Camille", "Dubois", "triathlon"),
    ("Yanis", "Moreau", "course à pied"),
    ("Sarah", "Laurent", "cyclisme"),
    ("Nathan", "Simon", "natation"),
]
GROUPS = [("Endurance du matin", "course à pied"), ("Cyclistes du week-end", "cyclisme")]


def uid() -> str:
    return uuid.uuid4().hex


def step(kind, minutes, lo=None, hi=None, ttype="rpe", note=None):
    return {
        "kind": kind, "duration_s": int(minutes * 60), "distance_m": None, "reps": None,
        "target_type": ttype if lo is not None else "open", "target_min": lo, "target_max": hi,
        "repeat_count": 1, "steps": [], "note": note,
    }


def repeat(count, inner):
    return {"kind": "repeat", "duration_s": None, "distance_m": None, "reps": None,
            "target_type": "open", "target_min": None, "target_max": None,
            "repeat_count": count, "steps": inner, "note": None}


TEMPLATES = [
    ("Footing facile 45 min", "course à pied", ["endurance"], [step("warmup", 10, 2, 3), step("active", 30, 3, 4), step("cooldown", 5, 1, 2)]),
    ("Fractionné 6 x 3 min", "course à pied", ["intensité"], [step("warmup", 15, 3, 4), repeat(6, [step("active", 3, 8, 9, note="Allure 10 km"), step("recovery", 2, 3, 4)]), step("cooldown", 10, 2, 3)]),
    ("Sortie longue vélo 2 h", "cyclisme", ["endurance", "base"], [step("warmup", 15, 55, 65, "ftp_pct"), step("active", 90, 65, 75, "ftp_pct"), step("cooldown", 15, 45, 55, "ftp_pct")]),
    ("Sweet spot 3 x 12 min", "cyclisme", ["seuil"], [step("warmup", 15, 55, 65, "ftp_pct"), repeat(3, [step("active", 12, 88, 94, "ftp_pct"), step("recovery", 5, 50, 55, "ftp_pct")]), step("cooldown", 10, 45, 55, "ftp_pct")]),
    ("Natation technique 1 500 m", "natation", ["technique"], [step("warmup", 10, 2, 3), step("active", 25, 5, 6), step("cooldown", 5, 1, 2)]),
]

WEEK_PATTERN = [  # (jour de semaine, indice modèle)
    (1, 0), (3, 1), (5, 0), (2, 3), (6, 2), (0, 4),
]


def streams_for(sport: str, duration_s: int, intensity: float):
    n = duration_s
    base_hr = 118 + 55 * intensity
    base_pw = (150 + 130 * intensity) if sport in ("cyclisme", "home_trainer", "triathlon") else None
    speed_kmh = {"cyclisme": 28, "triathlon": 24, "natation": 3, "course à pied": 11}.get(sport, 10) * (0.85 + 0.3 * intensity)
    lat0, lng0 = 36.8785, 10.3248
    t, hr, power, cad, speed, lat, lng, alt = [], [], [], [], [], [], [], []
    dist = 0.0
    for i in range(n):
        wave = math.sin(i / 240.0) * 0.08 + math.sin(i / 37.0) * 0.02
        t.append(i)
        hr.append(round(base_hr * (1 + wave) + random.uniform(-2, 2) + min(i, 300) / 300 * 6))
        power.append(round(base_pw * (1 + 3 * wave) + random.uniform(-15, 15)) if base_pw else None)
        cad.append(round(88 + 6 * wave * 10 + random.uniform(-3, 3)) if base_pw else round(168 + random.uniform(-4, 4)) if sport == "course à pied" else None)
        sp = speed_kmh * (1 + wave)
        speed.append(round(sp, 2))
        dist += sp / 3.6
        ang = dist / 1800.0
        lat.append(round(lat0 + 0.012 * math.sin(ang), 6))
        lng.append(round(lng0 + 0.016 * math.sin(ang * 0.5) * math.cos(ang), 6))
        alt.append(round(20 + 18 * math.sin(i / 400.0) + random.uniform(-0.3, 0.3), 1))
    return {"t": t, "hr": hr, "power": power, "cadence": cad, "speed": speed, "lat": lat, "lng": lng, "alt": alt}, dist


async def clean(org_id: str):
    """Supprime les données fictives de CETTE organisation uniquement."""
    seed_uids = [
        m["uid"] async for m in db_mod.memberships_col.find({"org_id": org_id, "seed": True}, {"uid": 1})
    ]
    # Candidats fictifs sans appartenance (ex. demande d'adhésion en attente).
    seed_uids += [r["uid"] async for r in db_mod.join_requests_col.find({"org_id": org_id, "seed": True}, {"uid": 1})]
    if seed_uids:
        await db_mod.daily_metrics_col.delete_many({"org_id": org_id, "uid": {"$in": seed_uids}})
    for col in (
        db_mod.activities_col, db_mod.activity_streams_col, db_mod.activity_comments_col,
        db_mod.workout_templates_col, db_mod.planned_workouts_col, db_mod.training_plans_col,
        db_mod.goals_col, db_mod.threshold_history_col, db_mod.groups_col,
        db_mod.memberships_col, db_mod.notifications_col, db_mod.rooms, db_mod.sess,
        db_mod.wellness_entries_col, db_mod.workout_comments_col, db_mod.join_requests_col,
        db_mod.invitations_col,
    ):
        await col.delete_many({"org_id": org_id, "seed": True})
    if seed_uids:
        await db_mod.users_col.delete_many({"_id": {"$in": seed_uids}, "seed": True})
    print("Données fictives de l'organisation supprimées.")


async def main():
    owner = await db_mod.users_col.find_one({"email": {"$regex": "^" + re.escape(EMAIL) + "$", "$options": "i"}})
    if not owner:
        raise SystemExit("Compte introuvable.")
    memberships = await db_mod.memberships_col.find(
        {"uid": owner["_id"], "role": {"$in": ["owner", "admin", "coach"]}, "status": "active"}
    ).to_list(50)
    orgs = {o["_id"]: o async for o in db_mod.orgs_col.find({"_id": {"$in": [m["org_id"] for m in memberships]}})}
    if ORG_ARG:
        wanted = ORG_ARG.strip().lower()
        matches = [m for m in memberships if m["org_id"] == ORG_ARG or wanted == (orgs.get(m["org_id"], {}).get("name") or "").lower()]
        if len(matches) != 1:
            names = ", ".join(f"{o.get('name')} ({oid})" for oid, o in orgs.items())
            raise SystemExit(f"Organisation introuvable ou ambiguë. Disponibles : {names}")
        membership = matches[0]
    else:
        if not memberships:
            raise SystemExit("Ce compte n'est coach/admin/owner d'aucune organisation.")
        membership = memberships[0]
    org_id = membership["org_id"]
    org_tag = org_id.replace("-", "")[:6]
    print(f"Organisation visée : {orgs.get(org_id, {}).get('name')} ({org_id})")
    await clean(org_id)
    if CLEAN:
        return
    coach_uid = owner["_id"]

    # Groupes et athlètes
    group_ids = []
    for name, sport in GROUPS:
        gid = uid()
        group_ids.append(gid)
        await db_mod.groups_col.insert_one({"_id": gid, "org_id": org_id, "name": name, "sport": sport, "coach_uids": [coach_uid], "created_at": NOW, "seed": True})
    athletes = []
    for i, (first, last, sport) in enumerate(ATHLETES):
        a_uid = f"seed-{uid()[:12]}"
        gid = group_ids[0] if sport in ("course à pied", "natation", "triathlon") and i % 2 == 0 else group_ids[1] if sport == "cyclisme" else None
        await db_mod.users_col.insert_one({
            "_id": a_uid, "email": f"demo.{first.lower()}.{last.lower()}.{org_tag}@example.invalid".replace("é", "e"),
            "email_verified": True, "first_name": first, "last_name": last, "locale": "fr", "phone": None, "photo_url": None,
            "athlete_profile": {"weight_kg": random.randint(55, 82), "hr_max": random.randint(182, 196), "hr_rest": random.randint(46, 58), "main_sport": sport},
            "health_consent": {"accepted": True, "at": NOW}, "created_at": NOW - timedelta(days=60), "updated_at": NOW, "seed": True,
        })
        await db_mod.memberships_col.insert_one({
            "_id": uid(), "org_id": org_id, "uid": a_uid, "role": "athlete", "group_ids": [gid] if gid else [],
            "status": "active", "created_at": NOW - timedelta(days=55), "invited_by": coach_uid, "seed": True,
        })
        athletes.append({"uid": a_uid, "name": f"{first} {last}", "sport": sport})

    # Seuils
    for a in athletes:
        if a["name"] == "Nathan Simon":
            continue  # scénario : athlète avec séances mais sans seuils
        sports = ["cyclisme"] if a["sport"] == "cyclisme" else ["course à pied"] if a["sport"] != "natation" else ["natation"]
        if a["sport"] == "triathlon":
            sports = ["cyclisme", "course à pied"]
        for sp in sports:
            await db_mod.threshold_history_col.insert_one({
                "_id": uid(), "org_id": org_id, "uid": a["uid"], "sport": sp,
                "effective_from": (TODAY - timedelta(days=120)).isoformat(),
                "ftp_w": random.randint(190, 290) if sp == "cyclisme" else None,
                "lthr_bpm": random.randint(165, 178), "threshold_pace_s_per_km": random.randint(235, 300) if sp == "course à pied" else None,
                "pace_500m_s": None, "css_s_per_100m": random.randint(88, 110) if sp == "natation" else None,
                "hr_max": random.randint(184, 196), "hr_rest": random.randint(46, 58), "zones_model": "coggan_7" if sp == "cyclisme" else "friel_5",
                "updated_at": NOW, "updated_by": coach_uid, "created_at": NOW, "seed": True,
            })

    # Modèles de séances
    tpl_ids = []
    for name, sport, tags, steps in TEMPLATES:
        tid = uid()
        tpl_ids.append((tid, name, sport, steps))
        await db_mod.workout_templates_col.insert_one({
            "_id": tid, "org_id": org_id, "owner_uid": coach_uid, "name": name, "sport": sport, "description": f"{name} : séance type du club.",
            "tags": tags, "steps": steps, **estimate_workout(steps), "created_at": NOW, "updated_at": NOW, "seed": True,
        })

    # Plan d'entraînement (4 semaines)
    items = []
    for w in range(4):
        for dow, ti in WEEK_PATTERN[:4]:
            _, name, sport, steps = tpl_ids[ti]
            items.append({"day_offset": w * 7 + dow, "template_id": tpl_ids[ti][0], "title": name, "sport": sport, "description": None, "steps": steps, **estimate_workout(steps)})
    await db_mod.training_plans_col.insert_one({
        "_id": uid(), "org_id": org_id, "owner_uid": coach_uid, "name": "Préparation 10 km, 4 semaines", "sport": "course à pied", "weeks": 4,
        "description": "Plan de reprise progressive avant la course de printemps.", "items": items, "created_at": NOW, "updated_at": NOW, "seed": True,
    })

    # Activités passées (8 semaines) + séances planifiées
    n_act = 0
    for a in athletes:
        for w in range(8, 0, -1):
            for dow, ti in random.sample(WEEK_PATTERN, 3):
                day = TODAY - timedelta(days=w * 7 - dow)
                if day >= TODAY:
                    continue
                tid, name, sport, steps = tpl_ids[ti]
                if a["sport"] != "triathlon" and sport != a["sport"]:
                    sport = a["sport"]
                    name = {"cyclisme": "Sortie vélo", "course à pied": "Footing", "natation": "Natation"}.get(sport, name)
                intensity = random.uniform(0.25, 0.9)
                duration = random.choice([1800, 2400, 3000, 3600])
                st, dist = streams_for(sport, duration, intensity)
                start = datetime(day.year, day.month, day.day, random.choice([7, 8, 12, 18]), random.choice([0, 15, 30]), tzinfo=UTC)
                thr = await resolve_thresholds_for_date(a["uid"], sport, start)
                metrics = compute_activity_metrics(st, duration_s=duration, distance_m=dist, sport=sport, thresholds=thr)
                act_id = uid()
                laps = [{"index": k + 1, "duration_s": duration / 5, "distance_m": dist / 5, "avg_power": None, "avg_hr": None, "avg_cadence": None} for k in range(5)]
                await db_mod.activities_col.insert_one({
                    "_id": act_id, "org_id": org_id, "uid": a["uid"], "sport": sport, "title": f"{name}", "start_time": start,
                    "duration_s": float(duration), "moving_time_s": float(duration), "distance_m": round(dist, 1),
                    "elevation_gain_m": metrics.get("elevation_gain_m"), "source": "fit", "source_ref": None, "dedup_hash": f"seed-{act_id}",
                    "thresholds_snapshot": thr, "metrics": metrics, "laps": laps, "rpe": random.randint(3, 8), "feeling": random.randint(2, 5),
                    "notes": random.choice([None, "Bonnes jambes.", "Un peu fatigué en fin de séance.", "Vent de face sur le retour."]),
                    "created_at": start, "updated_at": start, "seed": True,
                })
                await db_mod.activity_streams_col.insert_one({"activity_id": act_id, "org_id": org_id, "uid": a["uid"], "seed": True, **st})
                n_act += 1
                if random.random() < 0.3:
                    await db_mod.activity_comments_col.insert_one({
                        "_id": uid(), "activity_id": act_id, "org_id": org_id, "author_uid": coach_uid, "author_name": owner.get("first_name") or "Coach",
                        "author_role": "owner", "body": random.choice(["Beau travail, on garde ce rythme.", "Attention à la récupération cette semaine.", "Très régulier, bravo."]),
                        "created_at": start + timedelta(hours=5), "seed": True,
                    })
        # Séances planifiées à venir
        for w in range(0, 3):
            for dow, ti in WEEK_PATTERN[:3]:
                day = TODAY + timedelta(days=w * 7 + dow - TODAY.weekday())
                if day < TODAY:
                    continue
                tid, name, sport, steps = tpl_ids[ti]
                sport = a["sport"] if a["sport"] != "triathlon" else sport
                await db_mod.planned_workouts_col.insert_one({
                    "_id": uid(), "org_id": org_id, "uid": a["uid"], "date": day.isoformat(), "start_time": "18:00", "template_id": tid,
                    "title": name, "sport": sport, "description": None, "steps": steps, "coach_note": "Reste à l'écoute de tes sensations.",
                    "status": "planned", "activity_id": None, "compliance": None, **estimate_workout(steps),
                    "created_by": coach_uid, "created_at": NOW, "updated_at": NOW, "seed": True,
                })
        await recompute_pmc(org_id, a["uid"])

    # Objectifs
    goals = [("10 km de Tunis", "course à pied", 45, "A", 10000), ("Cyclo des plages", "cyclisme", 70, "B", 90000), ("Triathlon sprint", "triathlon", 95, "A", None)]
    for k, a in enumerate(athletes[:3]):
        title, sport, days, prio, d = goals[k]
        await db_mod.goals_col.insert_one({"_id": uid(), "org_id": org_id, "uid": a["uid"], "title": title, "date": (TODAY + timedelta(days=days)).isoformat(),
                                           "sport": sport, "priority": prio, "distance_m": d, "notes": "Objectif de la saison.", "created_at": NOW, "seed": True})

    # Sessions live (3 terminées, 1 à venir)
    for k, (title, days) in enumerate([("Séance collective du mardi", -12), ("Test de seuil vélo", -5), ("Fractionné en groupe", -2), ("Sortie longue du week-end", 3)]):
        when = (NOW + timedelta(days=days)).replace(hour=18, minute=0, second=0, microsecond=0)
        room = f"demo-{when.strftime('%Y%m%d')}-{uid()[:6]}"
        parts = sorted(a["uid"] for a in athletes[: 3 + k % 3]) + [coach_uid]
        finished = days < 0
        await db_mod.rooms.insert_one({
            "room_name": room, "org_id": org_id, "owner_uid": coach_uid, "group_id": group_ids[0], "title": title, "scheduled_at": when,
            "scheduled_end_at": when + timedelta(hours=1), "duration_s": 3600, "planned_workout_id": None, "planned_workout_snapshot": None,
            "participant_uids": sorted(set(parts)), "recording_operator_uids": [coach_uid], "participants": [], "count": 0, "egress_ids": [],
            "recording": False, "finished": finished, "finished_at": when + timedelta(hours=1) if finished else None,
            "created_at": NOW - timedelta(days=14), "updated_at": NOW, "seed": True,
        })
        await db_mod.sess.insert_one({"room_name": room, "org_id": org_id, "started_at": when.isoformat(),
                                      "ended_at": (when + timedelta(hours=1)).isoformat() if finished else None,
                                      "status": "finished" if finished else "waiting", "seed": True})

    # ── Scénarios du tableau de bord coach (À traiter, Aujourd'hui, Retours) ──
    by_name = {a["name"]: a for a in athletes}

    async def add_activity(a, when, title, sport, duration, intensity):
        st, dist = streams_for(sport, duration, intensity)
        thr = await resolve_thresholds_for_date(a["uid"], sport, when)
        metrics = compute_activity_metrics(st, duration_s=duration, distance_m=dist, sport=sport, thresholds=thr)
        act_id = uid()
        await db_mod.activities_col.insert_one({
            "_id": act_id, "org_id": org_id, "uid": a["uid"], "sport": sport, "title": title, "start_time": when,
            "duration_s": float(duration), "moving_time_s": float(duration), "distance_m": round(dist, 1),
            "elevation_gain_m": metrics.get("elevation_gain_m"), "source": "fit", "source_ref": None, "dedup_hash": f"seed-{act_id}",
            "thresholds_snapshot": thr, "metrics": metrics, "laps": [], "rpe": random.randint(6, 9), "feeling": random.randint(2, 4),
            "notes": None, "created_at": when, "updated_at": when, "seed": True,
        })
        await db_mod.activity_streams_col.insert_one({"activity_id": act_id, "org_id": org_id, "uid": a["uid"], "seed": True, **st})
        return act_id

    def planned_doc(a, day, start_time, status, activity_id=None, ti=0):
        tid, name, sport, steps = tpl_ids[ti]
        return {
            "_id": uid(), "org_id": org_id, "uid": a["uid"], "date": day.isoformat(), "start_time": start_time, "template_id": tid,
            "title": name, "sport": a["sport"] if a["sport"] not in ("triathlon",) else sport, "description": None, "steps": steps,
            "coach_note": None, "status": status, "activity_id": activity_id, "compliance": None, **estimate_workout(steps),
            "created_by": coach_uid, "created_at": NOW, "updated_at": NOW, "seed": True,
        }

    # Surcharge : Nathan enchaîne des séances très dures ces derniers jours.
    nathan = by_name["Nathan Simon"]
    for d in range(1, 7):
        h = NOW.replace(hour=7, minute=0, second=0, microsecond=0) - timedelta(days=d)
        await add_activity(nathan, h, "Séance très dure", "natation" if d % 2 else "course à pied", 5400, 0.97)
        await add_activity(nathan, h.replace(hour=18), "Deuxième séance du jour", "course à pied", 4200, 0.95)
    await recompute_pmc(org_id, nathan["uid"])

    # Aujourd'hui : une séance faite, une partielle, deux à faire.
    lea, hugo, camille, yanis, sarah = (by_name[n] for n in ("Léa Martin", "Hugo Bernard", "Camille Dubois", "Yanis Moreau", "Sarah Laurent"))
    today_dt = NOW.replace(hour=7, minute=30, second=0, microsecond=0)
    lea_act = await add_activity(lea, today_dt, "Footing", "course à pied", 2400, 0.5)
    cam_act = await add_activity(camille, today_dt, "Footing écourté", "course à pied", 1200, 0.4)
    await db_mod.planned_workouts_col.insert_many([
        planned_doc(lea, TODAY, "07:30", "done", lea_act, 0),
        planned_doc(camille, TODAY, "08:00", "partial", cam_act, 1),
        planned_doc(hugo, TODAY, "18:00", "planned", None, 3),
        planned_doc(yanis, TODAY, "19:00", "planned", None, 0),
    ])

    # Séances prévues non faites ces derniers jours.
    await db_mod.planned_workouts_col.insert_many([
        planned_doc(sarah, TODAY - timedelta(days=1), "18:00", "planned", None, 3),
        planned_doc(sarah, TODAY - timedelta(days=3), "18:00", "planned", None, 2),
        planned_doc(yanis, TODAY - timedelta(days=2), "18:00", "planned", None, 1),
    ])
    for a in (lea, camille, hugo, yanis, sarah):
        await recompute_pmc(org_id, a["uid"])

    # Fatigue signalée.
    await db_mod.wellness_entries_col.insert_one({
        "_id": uid(), "org_id": org_id, "uid": sarah["uid"], "date": TODAY.isoformat(), "sleep_h": 5.0, "sleep_quality": 2,
        "fatigue": 5, "soreness": 4, "stress": 4, "mood": 2, "hrv_ms": None, "resting_hr": None, "weight_kg": None,
        "notes": "Nuit courte, jambes lourdes.", "created_at": NOW, "updated_at": NOW, "seed": True,
    })

    # Retours des athlètes : commentaires non lus par le coach.
    hugo_act = await add_activity(hugo, NOW - timedelta(hours=20), "Sweet spot 3 x 12 min", "cyclisme", 3600, 0.8)
    hugo_planned = planned_doc(hugo, TODAY, "18:30", "planned", None, 3)
    await db_mod.planned_workouts_col.insert_one(hugo_planned)
    await db_mod.activity_comments_col.insert_many([
        {"_id": uid(), "activity_id": lea_act, "org_id": org_id, "author_uid": lea["uid"], "author_name": lea["name"], "author_role": "athlete",
         "body": "Bonnes sensations aujourd'hui, mais un petit point au mollet à la fin.", "created_at": NOW - timedelta(hours=3), "seed": True},
        {"_id": uid(), "activity_id": hugo_act, "org_id": org_id, "author_uid": hugo["uid"], "author_name": hugo["name"], "author_role": "athlete",
         "body": "Dur sur la dernière série, je n'ai pas pu tenir la puissance prévue.", "created_at": NOW - timedelta(hours=19), "seed": True},
    ])
    await db_mod.workout_comments_col.insert_one({
        "_id": uid(), "org_id": org_id, "planned_workout_id": hugo_planned["_id"], "author_uid": hugo["uid"], "author_name": hugo["name"],
        "author_role": "athlete", "body": "Je peux décaler la séance de ce soir à 19 h 30 ?", "created_at": NOW - timedelta(hours=1), "seed": True,
    })
    await db_mod.notifications_col.insert_many([
        {"_id": uid(), "recipient_uid": coach_uid, "org_id": org_id, "type": "workout_comment", "title": f"Nouveau commentaire de {hugo['name']}",
         "body": "Séance du jour : Je peux décaler la séance de ce soir à 19 h 30 ?", "link": "/app/calendar", "read": False,
         "created_at": NOW - timedelta(hours=1), "seed": True},
        {"_id": uid(), "recipient_uid": coach_uid, "org_id": org_id, "type": "activity_comment", "title": f"Nouveau commentaire de {lea['name']}",
         "body": "Footing : Bonnes sensations aujourd'hui, mais un petit point au mollet à la fin.", "link": f"/app/activities/{lea_act}",
         "read": False, "created_at": NOW - timedelta(hours=3), "seed": True},
        {"_id": uid(), "recipient_uid": coach_uid, "org_id": org_id, "type": "activity_comment", "title": f"Nouveau commentaire de {hugo['name']}",
         "body": "Sweet spot 3 x 12 min : Dur sur la dernière série, je n'ai pas pu tenir la puissance prévue.", "link": f"/app/activities/{hugo_act}",
         "read": False, "created_at": NOW - timedelta(hours=19), "seed": True},
    ])

    # Demande d'adhésion et invitation en attente.
    cand_uid = f"seed-{uid()[:12]}"
    await db_mod.users_col.insert_one({
        "_id": cand_uid, "email": f"demo.ines.rousseau.{org_tag}@example.invalid", "email_verified": True, "first_name": "Inès",
        "last_name": "Rousseau", "locale": "fr", "phone": None, "photo_url": None, "created_at": NOW, "updated_at": NOW, "seed": True,
    })
    await db_mod.join_requests_col.insert_one({
        "_id": uid(), "org_id": org_id, "uid": cand_uid, "requested_sports": ["course à pied"], "requested_group_id": None,
        "target_coach_uid": coach_uid, "message": "Bonjour, je cherche un coach pour préparer mon premier 10 km.", "status": "pending",
        "decision_note": None, "decided_by": None, "decided_at": None, "assigned_group_ids": [], "assigned_coach_uids": [],
        "created_at": NOW - timedelta(hours=6), "updated_at": NOW - timedelta(hours=6), "seed": True,
    })
    await db_mod.invitations_col.insert_one({
        "_id": uid(), "org_id": org_id, "email": f"demo.invite.{org_tag}@example.invalid", "role": "athlete", "group_ids": [], "coach_uids": [],
        "token_hash": uid() + uid(), "invited_by": coach_uid, "status": "pending", "expires_at": NOW + timedelta(days=6),
        "accepted_by": None, "accepted_at": None, "created_at": NOW - timedelta(days=1), "seed": True,
    })

    # Session live ouverte aujourd'hui.
    room = f"demo-{TODAY.strftime('%Y%m%d')}-{uid()[:6]}"
    when = NOW.replace(second=0, microsecond=0) + timedelta(hours=1)
    await db_mod.rooms.insert_one({
        "room_name": room, "org_id": org_id, "owner_uid": coach_uid, "group_id": group_ids[0], "title": "Séance collective du jour",
        "scheduled_at": when, "scheduled_end_at": when + timedelta(hours=1), "duration_s": 3600, "planned_workout_id": None,
        "planned_workout_snapshot": None, "participant_uids": sorted({a["uid"] for a in athletes[:4]} | {coach_uid}),
        "recording_operator_uids": [coach_uid], "participants": [], "count": 0, "egress_ids": [], "recording": False, "finished": False,
        "finished_at": None, "created_at": NOW - timedelta(days=1), "updated_at": NOW, "seed": True,
    })
    await db_mod.sess.insert_one({"room_name": room, "org_id": org_id, "started_at": when.isoformat(), "ended_at": None, "status": "waiting", "seed": True})

    print(f"OK : {len(athletes)} athlètes, {len(GROUPS)} groupes, {n_act} activités, {len(TEMPLATES)} modèles, 1 plan, 4 sessions.")


asyncio.run(main())
