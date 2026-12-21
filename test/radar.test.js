const { test } = require("node:test");
const assert = require("node:assert/strict");
const { validateChange, applyChange, view } = require("../utils/radarProfile");
const story = {
  id: "123", title: "A different database", topic: "data", embedding: "A".repeat(512),
  url: "https://example.org/db", published: 1723400000, points: 4, comments: 3, summary: "",
};
const request = { type: "saved", item: story, version: 0, value: true };

test("Radar rejects untrusted IDs, payloads and URLs", () => {
  for (const invalid of [
    null, {}, { ...request, userId: "other" }, { ...request, value: 1 },
    { ...request, type: "vote", value: 3 }, { type: "topics", value: ["private"], version: 0 },
    ...[{ id: { $ne: null } }, { url: "javascript:alert(1)" }, { embedding: "bad" },
      { url: "https://a:b@site.com" }, { title: "" }, { points: -1 }].map(extra => ({
      ...request, item: { ...story, ...extra },
    })),
  ]) assert.equal(validateChange(invalid), null);
});

test("likes, dislikes and saves have independent undo actions", () => {
  let profile = view();
  const change = (value) => { profile = { ...profile, ...applyChange(profile, validateChange(value)) }; };
  change(request);
  change({ ...request, type: "vote", value: -1 });
  assert.equal(profile.entries[0].saved, true);
  change({ ...request, value: false });
  assert.equal(profile.entries[0].vote, -1);
  change({ ...request, type: "vote", value: 0 });
  assert.deepEqual(profile.entries, []);
  change({ type: "topics", value: ["dev", "dev", "ai"], version: 1 });
  assert.deepEqual(profile.interests, ["dev", "ai"]);
  change({ type: "reset", version: 1 });
  assert.deepEqual(profile.interests, []);
});

test("bounded history retains bookmarks when old votes expire", () => {
  let p = applyChange(view(), request);
  for (let i = 0; i < 90; i++) {
    p = applyChange(p, { type: "vote", value: 1, item: { ...story, id: String(i) } });
  }
  assert.equal(p.entries.filter(e => e.vote).length, 80);
  assert.ok(p.entries.find(e => e.id === story.id).saved);
  for (let i = 0; i < 59; i++) p = applyChange(p, { ...request, item: { ...story, id: String(i) } });
  assert.equal(applyChange(p, { ...request, item: { ...story, id: "201" } }), null);
});

test("Radar API protects both reading and writing without an account", async (t) => {
  const base = await serve(t);
  for (const method of ["GET", "PATCH"]) {
    const res = await fetch(base, { method });
    assert.equal(res.status, 401);
    assert.match(res.headers.get("cache-control"), /no-store/);
  }
});

async function serve(t) {
  const express = require("express");
  const app = express();
  app.use(express.json());
  app.use("/api/radar", require("../routes/radarRoutes"));
  const server = app.listen(0, "127.0.0.1");
  await new Promise(resolve => server.once("listening", resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  return "http://127.0.0.1:" + server.address().port + "/api/radar/me";
}

test("Radar sync with real local MongoDB enforces account isolation and detects stale writes",
  { skip: !process.env.RADAR_TEST_MONGO }, async (t) => {
    const mongoose = require("mongoose");
    const jwt = require("jsonwebtoken");
    const User = require("../models/Users");
    const RadarProfile = require("../models/RadarProfile");
    const uri = process.env.RADAR_TEST_MONGO;
    assert.match(uri, /^mongodb:\/\/127\.0\.0\.1:\d+\/ami_local_test$/);
    await mongoose.connect(uri);
    const ids = [new mongoose.Types.ObjectId(), new mongoose.Types.ObjectId()];
    t.after(async () => {
      await User.deleteMany({ _id: { $in: ids } });
      await RadarProfile.deleteMany({ _id: { $in: ids } });
      await mongoose.disconnect();
    });
    process.env.JWT_SECRET = require("crypto").randomUUID();
    const tokens = await Promise.all(ids.map(async id => {
      const username = "u" + id;
      await User.create({ _id: id, username, email: username + "@example.invalid", password: "unused" });
      return jwt.sign({ id: String(id), username }, process.env.JWT_SECRET, { expiresIn: 60 });
    }));
    const base = await serve(t);
    async function call(index, body, status = 200) {
      const res = await fetch(base, { method: body ? "PATCH" : "GET",
        headers: { Authorization: "Bearer " + tokens[index], "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined });
      assert.equal(res.status, status);
      return res.json();
    }
    assert.deepEqual(await call(0), view());
    const saved = await call(0, request);
    assert.equal(saved.version, 1);
    assert.deepEqual(await call(1), view());
    assert.equal((await call(0)).entries[0].saved, true);
    assert.equal((await call(0, request, 409)).version, 1);
    await call(1, { ...request, userId: String(ids[0]) }, 400);
    const prefs = await call(0, { type: "topics", version: 1, value: ["data"] });
    assert.deepEqual(prefs.interests, ["data"]);
    await call(0, { ...request, type: "vote", value: 1, version: 2 });
    const latest = await call(0);
    assert.equal(latest.entries[0].vote, 1);
    assert.equal(latest.entries[0].saved, true);
    assert.equal((await call(0, { type: "reset", version: 3 })).entries.length, 0);
    await User.updateOne({ _id: ids[0] }, { $inc: { authVersion: 1 } });
    await call(0, null, 401);
  });
