import test from "node:test";
import assert from "node:assert/strict";
import {
  alignPosturePackets,
  buildPoseWorldMessage,
  decodeBase64,
  findPacketIndexAt,
  indicesToSend,
  type ReplayPacket,
} from "../src/lib/postureReplay.ts";

function v7Packet(label = 0, seq = 1) {
  const buf = new Uint8Array(11 + 33 * 8);
  const view = new DataView(buf.buffer);
  buf[0] = 7;
  buf[1] = label;
  buf[2] = 255;
  view.setUint16(3, seq, false);
  view.setUint16(7, 720, false);
  view.setUint16(9, 1280, false);
  for (let i = 0; i < 33; i++) {
    const off = 11 + i * 8;
    const raw = 2048;
    buf[off] = (raw >> 4) & 0xff;
    buf[off + 1] = ((raw & 0x0f) << 4) | ((raw >> 8) & 0x0f);
    buf[off + 2] = raw & 0xff;
    buf[off + 3] = (raw >> 4) & 0xff;
    buf[off + 4] = ((raw & 0x0f) << 4) | ((raw >> 8) & 0x0f);
    buf[off + 5] = raw & 0xff;
    buf[off + 6] = (raw >> 4) & 0xff;
    buf[off + 7] = ((raw & 0x0f) << 4) | 15;
  }
  return buf;
}

const b64 = (bytes: Uint8Array) => Buffer.from(bytes).toString("base64");
const rp = (t: number): ReplayPacket => ({ t, bytes: new Uint8Array(1) });

test("decodeBase64 round-trips bytes", () => {
  const bytes = v7Packet();
  assert.deepEqual(decodeBase64(b64(bytes)), bytes);
});

test("alignPosturePackets uses server_ts - video start, drops earlier packets and sorts", () => {
  const start = 1_000_000;
  const out = alignPosturePackets(
    [
      { server_ts: start + 500, participant: "a", packet_b64: b64(v7Packet(0, 2)) },
      { server_ts: start - 100, participant: "a", packet_b64: b64(v7Packet(0, 1)) },
      { server_ts: start + 100, participant: "a", packet_b64: b64(v7Packet(0, 3)) },
    ],
    start
  );
  assert.deepEqual(out.map((p) => p.t), [100, 500]);
});

test("findPacketIndexAt returns the last packet at or before the time", () => {
  const packets = [rp(0), rp(40), rp(80), rp(200)];
  assert.equal(findPacketIndexAt(packets, -1), -1);
  assert.equal(findPacketIndexAt(packets, 0), 0);
  assert.equal(findPacketIndexAt(packets, 79), 1);
  assert.equal(findPacketIndexAt(packets, 80), 2);
  assert.equal(findPacketIndexAt(packets, 10_000), 3);
  assert.equal(findPacketIndexAt([], 50), -1);
});

test("indicesToSend plays every new packet, but only the current one after a seek or in pause", () => {
  assert.deepEqual(indicesToSend(-1, -1, true), []);
  assert.deepEqual(indicesToSend(4, 4, true), []);
  assert.deepEqual(indicesToSend(4, 7, true), [5, 6, 7]);
  assert.deepEqual(indicesToSend(4, 400, true), [400]);   // saut en avant
  assert.deepEqual(indicesToSend(40, 10, true), [10]);    // saut en arrière
  assert.deepEqual(indicesToSend(4, 7, false), [7]);      // pause + déplacement du curseur
  assert.deepEqual(indicesToSend(-1, 0, true), [0]);
});

test("buildPoseWorldMessage builds poseWorld for v7 and ignores lost or v6 packets", () => {
  const msg = buildPoseWorldMessage(v7Packet(1));
  assert.ok(msg);
  assert.equal(msg.type, "poseWorld");
  assert.equal(msg.world.length, 33);
  assert.equal(msg.vis.length, 33);
  assert.equal(msg.label, "assis");
  assert.equal(msg.lag, 0);

  const lost = new Uint8Array(11);
  lost[0] = 7;
  lost[1] = 254;
  assert.equal(buildPoseWorldMessage(lost), null);

  const v6 = v7Packet();
  v6[0] = 6;
  assert.equal(buildPoseWorldMessage(v6.subarray(0, 11 + 33 * 5)), null);
  assert.equal(buildPoseWorldMessage(new Uint8Array(3)), null);
});
