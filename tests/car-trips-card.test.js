// The card itself is tested in the Proof Plus repository; here: this copy loads, and is the same file.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const CARD = "../custom_components/ddpai/www/car-trips-card.js";
const TWIN = "../../proof-repo/custom_components/proof_plus/www/car-trips-card.js";

test("the card finds the dashcam's own entities", () => {
  const L = require(CARD);
  const e = (entity_id, translation_key) => ({ entity_id, device_id: "d", translation_key, platform: "ddpai" });
  const all = Object.fromEntries([e("sensor.cam_driven_this_week", "distance_week"), e("sensor.cam_last_trip", "last_trip"),
    e("sensor.cam_speed", "speed"), e("sensor.cam_state", "state")].map((x) => [x.entity_id, x]));
  assert.deepEqual(L.complete({ entity: "sensor.cam_driven_this_week" }, all),
    { entity: "sensor.cam_driven_this_week", last_trip: "sensor.cam_last_trip", speed: "sensor.cam_speed", state: "sensor.cam_state" });
});
test("both integrations ship the same card", { skip: !fs.existsSync(path.join(__dirname, TWIN)) && "the other repository is not next to this one" }, () => {
  const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8").replace(/\r\n/g, "\n");
  assert.equal(read(CARD), read(TWIN));
});
