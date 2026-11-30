/* Collect a complete, private note membership snapshot. No server writes. */
(function (root) {
  "use strict";

  const OWNER = "komaki_kousuke";
  const pick = (object, ...keys) => {
    for (const key of keys) {
      if (object?.[key] !== undefined && object[key] !== null) return object[key];
    }
    return null;
  };

  class RosterError extends Error {
    constructor(code, retryAfterSeconds = 0) {
      super(code);
      this.code = code;
      this.retryAfterSeconds = retryAfterSeconds;
    }
  }

  function normalizeMember(member) {
    if (!member || typeof member !== "object" || Array.isArray(member)) {
      throw new RosterError("INVALID_MEMBER");
    }
    const user = member.user ?? member.member?.user ?? member.member ?? member.creator ?? member;
    const noteId = pick(user, "urlname", "noteId", "urlName") ?? pick(member, "noteId", "urlname");
    if (typeof noteId !== "string" || !/^[A-Za-z0-9_][A-Za-z0-9_-]{0,99}$/.test(noteId)) {
      throw new RosterError("INVALID_NOTE_ID");
    }
    const displayName = pick(user, "name", "nickname", "displayName") ?? pick(member, "displayName", "name");
    if (displayName !== null && typeof displayName !== "string") throw new RosterError("INVALID_NAME");
    const isKicked = pick(member, "isKicked", "is_kicked") ?? false;
    if (typeof isKicked !== "boolean") throw new RosterError("INVALID_KICKED_FLAG");
    // subscriptionInfo is the field returned by the live note API on 2026-11-30.
    const subscriptions = member.subscriptionInfo ?? member.subscriptions ?? member.circleSubscriptions
      ?? member.subscriptionHistories ?? (member.subscription ? [member.subscription] : []);
    if (!Array.isArray(subscriptions)) throw new RosterError("INVALID_SUBSCRIPTIONS");
    return {
      noteId,
      displayName: displayName ?? noteId,
      isKicked,
      subscriptions: subscriptions.map(subscription => {
        if (!subscription || typeof subscription !== "object" || Array.isArray(subscription)) {
          throw new RosterError("INVALID_SUBSCRIPTION");
        }
        const result = {
          joinedAt: pick(subscription, "joinedAt", "joined_at", "createdAt"),
          leftAt: pick(subscription, "leftAt", "left_at"),
          isCanceled: pick(subscription, "isCanceled", "is_canceled") ?? false,
          renewalDate: pick(subscription, "renewalDate", "renewal_date"),
          kind: pick(subscription, "kind"),
        };
        if (typeof result.isCanceled !== "boolean") throw new RosterError("INVALID_CANCELED_FLAG");
        for (const key of ["joinedAt", "leftAt", "renewalDate", "kind"]) {
          const value = result[key];
          if (value !== null && typeof value !== "string" && typeof value !== "number") {
            throw new RosterError("INVALID_SUBSCRIPTION_FIELD");
          }
          if (typeof value === "number" && !Number.isFinite(value)) {
            throw new RosterError("INVALID_SUBSCRIPTION_FIELD");
          }
        }
        // Contact information, prices, payment methods, and invitation URLs are omitted.
        return result;
      }),
    };
  }

  function parsePage(json) {
    const data = json?.data ?? json;
    const rawMembers = Array.isArray(data) ? data : data?.members ?? data?.contents ?? data?.items;
    if (!Array.isArray(rawMembers)) throw new RosterError("INVALID_PAGE");
    const rawTotal = pick(data, "totalCount", "total", "count", "memberCount")
      ?? pick(json, "totalCount", "total", "count", "memberCount");
    // A count is mandatory for unattended collection; an incomplete list never becomes a snapshot.
    if ((typeof rawTotal !== "number" && typeof rawTotal !== "string") || rawTotal === ""
        || !Number.isSafeInteger(Number(rawTotal)) || Number(rawTotal) < 0) {
      throw new RosterError("INVALID_TOTAL");
    }
    const isLastPage = pick(data, "isLastPage", "is_last_page") ?? pick(json, "isLastPage", "is_last_page");
    if (typeof isLastPage !== "boolean") throw new RosterError("MISSING_END_MARKER");
    if (!rawMembers.length && !isLastPage) throw new RosterError("EMPTY_INTERMEDIATE_PAGE");
    return {members: rawMembers.map(normalizeMember), total: Number(rawTotal), isLastPage};
  }

  async function collect(options = {}) {
    const origin = options.origin ?? root.location?.origin;
    if (origin !== "https://note.com") throw new RosterError("WRONG_ORIGIN");
    const fetchPage = options.fetch ?? root.fetch.bind(root);
    const sleep = options.sleep ?? (ms => new Promise(resolve => setTimeout(resolve, ms)));
    const now = options.now ?? Date.now;
    const uuid = options.uuid ?? (() => root.crypto.randomUUID());
    const delayMs = options.delayMs ?? 2500;
    const maxPages = options.maxPages ?? 100;
    const previousCount = options.previousCount;
    let requestCount = 0;

    async function request(page) {
      if (requestCount++) await sleep(delayMs);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 30000);
      try {
        const response = await fetchPage(`/api/v2/circle/members?page=${page}`, {
          credentials: "same-origin", cache: "no-store",
          headers: {Accept: "application/json"}, signal: controller.signal,
        });
        if (response.status === 401) throw new RosterError("LOGIN_REQUIRED");
        if (response.status === 403 || response.status === 429) {
          const raw = response.headers?.get("Retry-After");
          let seconds = Number(raw);
          if (raw && !Number.isFinite(seconds)) seconds = Math.ceil((Date.parse(raw) - now()) / 1000);
          throw new RosterError("NOTE_ACCESS_LIMIT", Math.max(1800, Number.isFinite(seconds) ? seconds : 0));
        }
        if (!response.ok) throw new RosterError("NOTE_HTTP_" + response.status, response.status >= 500 ? 1800 : 0);
        let json;
        try { json = await response.json(); }
        catch (_) { throw new RosterError("INVALID_JSON", 1800); }
        return parsePage(json);
      } catch (error) {
        if (error instanceof RosterError) throw error;
        throw new RosterError(error?.name === "AbortError" ? "NOTE_TIMEOUT" : "NOTE_CONNECTION", 1800);
      } finally { clearTimeout(timer); }
    }

    const all = [];
    const seen = new Set();
    let total = null;
    let firstPage;
    let pageCount = 0;
    let reachedEnd = false;
    for (let page = 1; page <= maxPages; page++) {
      const result = await request(page);
      if (total === null) { total = result.total; firstPage = result; }
      if (result.total !== total) throw new RosterError("TOTAL_CHANGED", 1800);
      for (const member of result.members) {
        const identity = member.noteId.toLowerCase();
        if (seen.has(identity)) throw new RosterError("DUPLICATE_MEMBER", 1800);
        seen.add(identity);
        all.push(member);
      }
      if (all.length > total) throw new RosterError("COUNT_MISMATCH", 1800);
      pageCount = page;
      if (result.isLastPage) { reachedEnd = true; break; }
    }
    if (!reachedEnd) throw new RosterError("PAGE_LIMIT", 1800);
    if (total !== all.length) throw new RosterError("COUNT_MISMATCH", 1800);
    if (total === 0 && previousCount > 0) throw new RosterError("UNEXPECTED_EMPTY_ROSTER", 1800);
    // Recheck the first page after paging to detect joins/leaves during collection.
    if (pageCount > 1) {
      const repeated = await request(1);
      if (JSON.stringify(repeated) !== JSON.stringify(firstPage)) throw new RosterError("ROSTER_CHANGED", 1800);
    }
    return {version: 1, ownerNoteId: OWNER, snapshotId: uuid(), capturedAt: now(), complete: true,
      reportedTotal: total, pageCount, members: all};
  }

  const api = {collect, normalizeMember, parsePage, RosterError};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ShirokumaNoteMembers = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
