"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {collect, normalizeMember} = require("../scripts/note_membership_roster.js");

function member(id, extra = {}) {
  return {urlname: id, name: id, isKicked: false,
    subscriptionInfo: [{joinedAt: "2026-11-01T00:00:00+09:00", leftAt: null,
      isCanceled: true, renewalDate: "2026-12-01", kind: "monthly", price: 300,
      paymentMethod: "private", invitationUrl: "private"}], ...extra};
}
function page(members, total, last) { return {data: {members, totalCount: total, isLastPage: last}}; }
function fixture(responses) {
  const calls = [], waits = [];
  const options = {origin: "https://note.com", previousCount: 67,
    now: () => 1796032800000, uuid: () => "test-snapshot", sleep: async n => waits.push(n),
    fetch: async (url, init) => {
      calls.push({url, init});
      const next = responses.shift();
      if (!next) throw new Error("Unexpected request");
      return next.status ? next : {status: 200, ok: true, json: async () => next};
    }};
  return {options, calls, waits};
}

test("normalizes live subscriptionInfo without copying payment/contact fields", () => {
  const result = normalizeMember(member("creator", {membershipSettings: {contactEmail: "private"}}));
  assert.deepEqual(result.subscriptions, [{joinedAt: "2026-11-01T00:00:00+09:00", leftAt: null,
    isCanceled: true, renewalDate: "2026-12-01", kind: "monthly"}]);
  assert.ok(!JSON.stringify(result).includes("private"));
});
test("collects all pages, spaces requests, and checks the first page again", async () => {
  const first = page([member("first")], 2, false);
  const f = fixture([first, page([member("second")], 2, true), first]);
  const result = await collect(f.options);
  assert.equal(result.complete, true);
  assert.equal(result.members.length, 2);
  assert.equal(result.pageCount, 2);
  assert.equal(result.ownerNoteId, "komaki_kousuke");
  assert.deepEqual(f.calls.map(x => x.url), ["/api/v2/circle/members?page=1",
    "/api/v2/circle/members?page=2", "/api/v2/circle/members?page=1"]);
  assert.deepEqual(f.waits, [2500, 2500]);
  assert.equal(f.calls[0].init.credentials, "same-origin");
});
for (const status of [403, 429]) test(`stops immediately on ${status} and defers for at least 30 minutes`, async () => {
  const f = fixture([{status, ok: false, headers: {get: () => "3600"}}]);
  await assert.rejects(collect(f.options), e => e.code === "NOTE_ACCESS_LIMIT" && e.retryAfterSeconds === 3600);
  assert.equal(f.calls.length, 1);
});
test("does not create a partial snapshot when totals change", async () => {
  const f = fixture([page([member("first")], 2, false), page([member("second")], 3, true)]);
  await assert.rejects(collect(f.options), e => e.code === "TOTAL_CHANGED");
});
test("rejects duplicate identities regardless of case", async () => {
  const f = fixture([page([member("first")], 2, false), page([member("FIRST")], 2, true)]);
  await assert.rejects(collect(f.options), e => e.code === "DUPLICATE_MEMBER");
});
test("detects a join/leave with unchanged total between pages", async () => {
  const f = fixture([page([member("first")], 2, false), page([member("second")], 2, true),
    page([member("new")], 2, false)]);
  await assert.rejects(collect(f.options), e => e.code === "ROSTER_CHANGED");
});
test("refuses to replace a nonempty roster with zero members unattended", async () => {
  const f = fixture([page([], 0, true)]);
  await assert.rejects(collect(f.options), e => e.code === "UNEXPECTED_EMPTY_ROSTER");
});
test("requires both count and explicit end-of-list evidence", async () => {
  const f = fixture([{data: {members: [member("creator")], totalCount: 1}}]);
  await assert.rejects(collect(f.options), e => e.code === "MISSING_END_MARKER");
});
test("never starts outside the note origin", async () => {
  const f = fixture([]);
  f.options.origin = "https://example.com";
  await assert.rejects(collect(f.options), e => e.code === "WRONG_ORIGIN");
  assert.equal(f.calls.length, 0);
});
