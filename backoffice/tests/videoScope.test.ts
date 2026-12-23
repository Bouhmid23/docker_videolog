import test from "node:test";
import assert from "node:assert/strict";
import { alertsForVideo, coachVideoFor, markersForVideo } from "../src/components/analysis/videoScope.ts";
import type { CoachMarker, SessionAlert } from "../src/types.ts";

const alert = (id: string, ts: number): SessionAlert => ({ id, type: "hr_max", ts, pts_ms: 999999 });
const marker = (id: string, recording_id?: string | null): CoachMarker => ({
  id, recording_id, room_name: "r", org_id: "o", pts_ms: 0, label: id, category: "general",
});

test("chaque vidéo ne garde que ses alertes, datées depuis son début", () => {
  const alerts = [alert("a", 101_000), alert("b", 500_000)];
  assert.deepEqual(alertsForVideo(alerts, 100_000, 60_000).map((a) => [a.id, a.pts_ms]), [["a", 1000]]);
  assert.deepEqual(alertsForVideo(alerts, 490_000, 60_000).map((a) => [a.id, a.pts_ms]), [["b", 10_000]]);
});

test("une alerte juste avant le début est ramenée à zéro, plus tôt elle est écartée", () => {
  const out = alertsForVideo([alert("a", 99_000), alert("b", 90_000)], 100_000, 60_000);
  assert.deepEqual(out.map((a) => [a.id, a.pts_ms]), [["a", 0]]);
});

test("sans vidéo, toutes les alertes restent", () => {
  assert.equal(alertsForVideo([alert("a", 1), alert("b", 2)], null, 0).length, 2);
});

test("les repères suivent leur vidéo, ceux sans vidéo restent partout", () => {
  const markers = [marker("v1", "eg1"), marker("v2", "eg2"), marker("ancien"), marker("groupe", null)];
  assert.deepEqual(markersForVideo(markers, "eg2").map((m) => m.id), ["v2", "ancien", "groupe"]);
});

const video = (egress_id: string, participant_uid: string, start: string, extra = {}) => ({
  egress_id, participant_uid, video_started_at: start, duration_s: 60, ...extra,
});

test("la vidéo liée du coach accompagne celle du sportif, et seulement celle-là", () => {
  const ath1 = video("a1", "ath", "2026-12-03T10:00:00Z");
  const ath2 = video("a2", "ath", "2026-12-03T11:00:00Z");
  const coach = video("c1", "coach", "2026-12-03T10:00:03Z", { linked_egress_id: "a1" });
  const coaches = new Set(["coach"]);
  assert.equal(coachVideoFor([ath1, ath2, coach], ath1, coaches)?.egress_id, "c1");
  assert.equal(coachVideoFor([ath1, ath2, coach], ath2, coaches), undefined);
});

test("un ancien enregistrement sans lien accompagne la vidéo de la même période", () => {
  const ath = video("a1", "ath", "2026-12-03T10:00:00Z");
  const coach = video("c1", "coach", "2026-12-03T10:00:30Z");
  const later = video("c2", "coach", "2026-12-03T12:00:00Z");
  const coaches = new Set(["coach"]);
  assert.equal(coachVideoFor([ath, later, coach], ath, coaches)?.egress_id, "c1");
  assert.equal(coachVideoFor([ath, coach], coach, coaches), undefined);
});
