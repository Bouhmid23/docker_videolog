import test from "node:test";
import assert from "node:assert/strict";
import {
  ENGO_CHRONO_MAX_MS,
  ENGO_ICONS,
  buildChronoMessage,
  buildIconMessage,
  buildTextMessage,
  clampMs,
  createEngoChrono,
  formatEngoMs,
  getEngoStatus,
  isEngoGating,
  onEngoStatus,
  parseEngoDuration,
  parseEngoStatus,
  setEngoStatus,
  clearEngoStatus,
} from "../src/components/live/codecs/engo.ts";

const enc = (o: unknown) => new TextEncoder().encode(JSON.stringify(o));

test("engo : contrat des messages (texte, picto, chrono) et validations", () => {
  assert.equal(buildTextMessage("c", "x".repeat(100)).text?.length, 70);
  const ic = buildIconMessage("c", "congrats");
  assert.equal(ic.type, "icon");
  assert.equal(ic.icon, "congrats");
  assert.equal(ic.ttl, 5000);
  assert.throws(() => buildIconMessage("c", "inconnu"));
  const ch = buildChronoMessage("c", "start", "down", 90000);
  assert.equal(ch.mode, "down");
  assert.equal(ch.valueMs, 90000);
  assert.equal(buildChronoMessage("c", "start", "up", 60000).valueMs, 0);
  assert.equal(buildChronoMessage("c", "start", "down", 1e9).valueMs, ENGO_CHRONO_MAX_MS);
  assert.equal(buildChronoMessage("c", "pause").mode, undefined);
  assert.throws(() => buildChronoMessage("c", "start", "tout" as never, 1000));
  assert.throws(() => buildChronoMessage("c", "saut" as never));
  assert.ok(ENGO_ICONS.every((i) => (i.kind === "img" || i.kind === "anim") && Number.isInteger(i.id) && i.symbol));
  assert.notEqual(buildTextMessage("c", "a").id, buildTextMessage("c", "a").id);
});

test("engo : lecture et affichage des durées (mm:ss)", () => {
  assert.equal(parseEngoDuration("1:30"), 90000);
  assert.equal(parseEngoDuration("90"), 90000);
  assert.equal(parseEngoDuration("00:05"), 5000);
  assert.equal(parseEngoDuration("1:75"), null);
  assert.equal(parseEngoDuration("abc"), null);
  assert.equal(parseEngoDuration(""), null);
  assert.equal(formatEngoMs(65000), "01:05");
  assert.equal(formatEngoMs(-5), "00:00");
  assert.equal(clampMs(Number.NaN), 0);
});

test("engo : chrono du coach (décompte, compte, pause, reprise, fin)", () => {
  let now = 1000;
  const c = createEngoChrono(() => now);
  assert.equal(c.state, "stopped");
  c.start("down", 60000);
  now += 10000;
  assert.equal(c.value(), 50000);
  c.pause();
  now += 20000;
  assert.equal(c.value(), 50000);
  assert.equal(c.state, "paused");
  c.resume();
  now += 5000;
  assert.equal(c.value(), 45000);
  now += 60000;
  assert.equal(c.value(), 0);
  assert.equal(c.state, "done");
  c.start("up", 5000);
  now += 3000;
  assert.equal(c.value(), 3000);   // le compte part toujours de 0
  assert.equal(c.state, "running");
  c.stop();
  assert.equal(c.state, "stopped");
  assert.equal(c.value(), 0);
  c.start("down", 0);
  assert.equal(c.state, "done");
  c.apply({ v: 1, id: "x", type: "chrono", ts: 0, action: "start", mode: "down", valueMs: 1000 });
  assert.equal(c.value(), 1000);
});

test("engo : état des lunettes (engo_status) lu, périmé après 30 s, avec notification", () => {
  assert.equal(parseEngoStatus(enc({ v: 1, connected: true, ts: 5 }))?.connected, true);
  assert.equal(parseEngoStatus(enc({ v: 2, connected: true })), null);
  assert.equal(parseEngoStatus(enc({ v: 1, connected: "oui" })), null);
  assert.equal(parseEngoStatus(new TextEncoder().encode("pas du json")), null);
  assert.equal(getEngoStatus("inconnu-xyz"), null);
  const seen: string[] = [];
  const off = onEngoStatus((id) => seen.push(id));
  setEngoStatus("s-test", true, 1000);
  assert.equal(getEngoStatus("s-test", 1000 + 29000), true);
  assert.equal(getEngoStatus("s-test", 1000 + 31000), null);
  setEngoStatus("s-test", false, 2000);
  assert.equal(getEngoStatus("s-test", 2000), false);
  assert.deepEqual(seen, ["s-test", "s-test"]);
  off();
  clearEngoStatus("s-test");
  assert.equal(getEngoStatus("s-test"), null);
});

test("engo : affichage conditionnel seulement avec ?engoGate=1", () => {
  assert.equal(isEngoGating(""), false);
  assert.equal(isEngoGating("?engoGate=1"), true);
  assert.equal(isEngoGating("?engoGate=0"), false);
});
