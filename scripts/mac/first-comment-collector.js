(() => {
  "use strict";
  const VERSION = 2;
  const LOCK = "shirokuma_update_lock_v1";
  const STATE = "shirokuma_last_run_v1";
  const ACCESS = "shirokuma_first_comment_access_v2";
  const COVERAGE = "shirokuma_comment_index_coverage_v2";
  const GAP_MS = 3000;
  const COOLDOWN_MS = 30 * 60 * 1000;
  const RECHECK_MS = 6 * 60 * 60 * 1000;
  const LOOKBACK_MS = 7 * 24 * 60 * 60 * 1000;
  const MAX_PAGES = 20;
  const startedAt = new Date().toISOString();
  const now = Date.now();
  const cutoff = now - LOOKBACK_MS;
  const monthOf = value => {
    const d = new Date(value);
    if (!Number.isFinite(d.getTime())) return "";
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit"
    }).formatToParts(d);
    return parts.find(p => p.type === "year").value + "-" +
      parts.find(p => p.type === "month").value;
  };
  const MONTH = monthOf(now);
  const months = [...new Set([monthOf(cutoff), MONTH])];
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const read = (key, fallback) => {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  };
  if (location.hostname !== "note.com") return "note.comの既存タブが必要です。";
  const prior = read(STATE, null);
  const access = read(ACCESS, {});
  if (Date.parse(access.resumeAfter || "") > now) {
    return "アクセス制限のため保留中。再開予定: " + access.resumeAfter;
  }
  const active = read(LOCK, null);
  if (active && now - Date.parse(active.heartbeatAt || active.startedAt) < COOLDOWN_MS) {
    return "すでに更新処理中です。";
  }
  const continuing = prior && prior.version === VERSION &&
    prior.state === "paused" && prior.phase === "comments";
  localStorage.setItem(LOCK, JSON.stringify({startedAt, heartbeatAt: startedAt}));
  const progress = {month: MONTH, commentWindowStart: new Date(cutoff).toISOString(),
    pages: 0, newWorks: 0, savedWorks: 0, commentsChecked: 0,
    commentsEligible: 0, commentsSkipped: 0, commentErrors: 0,
    noteRequests: 0, newCandidates: 0};
  let phase = continuing ? "comments" : "articles";
  const writeState = extra => localStorage.setItem(STATE, JSON.stringify({
    version: VERSION, state: "running", startedAt, phase,
    updatedAt: new Date().toISOString(), result: {...progress}, ...extra
  }));
  const heartbeat = () => localStorage.setItem(LOCK, JSON.stringify({
    startedAt, heartbeatAt: new Date().toISOString()
  }));
  writeState({});

  (async () => {
    const stores = new Map();
    const notesByKey = new Map();
    const commentOwners = new Map();
    for (const month of months) {
      const notes = read("shirokuma_notes_" + month + "_v1", {month, works: []});
      const comments = read("shirokuma_first_comments_" + month + "_v1", {});
      const drafts = read("shirokuma_intro_drafts_" + month + "_v1", {version: 1, month, works: []});
      if (!Array.isArray(notes.works) || !Array.isArray(drafts.works) ||
          !comments || typeof comments !== "object" || Array.isArray(comments)) {
        throw new Error("保存データの形式が不正です。既存データを維持して停止しました。");
      }
      stores.set(month, {notes, comments, drafts});
      for (const note of notes.works) {
        notesByKey.set(note.key, note);
        commentOwners.set(note.key, month);
      }
    }
    const saveNotes = () => {
      for (const [month, store] of stores) {
        store.notes = {...store.notes, month, updatedAt: new Date().toISOString(),
          works: [...notesByKey.values()].filter(note =>
            (commentOwners.get(note.key) || monthOf(note.publishedAt)) === month
          ).sort((a, b) => Date.parse(b.publishedAt) - Date.parse(a.publishedAt))};
        store.notes.newestKey = store.notes.works[0]?.key || null;
        localStorage.setItem("shirokuma_notes_" + month + "_v1", JSON.stringify(store.notes));
      }
      progress.savedWorks = stores.get(MONTH).notes.works.length;
    };
    const getComment = note => stores.get(commentOwners.get(note.key))?.comments[note.key];
    const saveComment = (note, value) => {
      const month = commentOwners.get(note.key);
      stores.get(month).comments[note.key] = value;
      localStorage.setItem("shirokuma_first_comments_" + month + "_v1",
        JSON.stringify(stores.get(month).comments));
    };
    const accessError = control => Object.assign(
      new Error("HTTP " + control.status + ": " + control.path),
      {accessPaused: true, resumeAfter: control.resumeAfter, status: control.status, path: control.path}
    );
    async function getJSON(path) {
      let control = read(ACCESS, {});
      if (Date.parse(control.resumeAfter || "") > Date.now()) throw accessError(control);
      const wait = Math.max(0, (control.lastRequestAt || 0) + GAP_MS - Date.now());
      if (wait) await sleep(wait);
      control = read(ACCESS, {});
      if (Date.parse(control.resumeAfter || "") > Date.now()) throw accessError(control);
      heartbeat();
      control.lastRequestAt = Date.now();
      localStorage.setItem(ACCESS, JSON.stringify(control));
      progress.noteRequests++;
      writeState({});
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 25000);
      try {
        const response = await fetch(path, {credentials: "same-origin", cache: "no-store",
          signal: controller.signal});
        if (response.status === 403 || response.status === 429) {
          control = {...control, status: response.status, path,
            resumeAfter: new Date(Date.now() + COOLDOWN_MS).toISOString()};
          localStorage.setItem(ACCESS, JSON.stringify(control));
          throw accessError(control);
        }
        if (!response.ok) throw new Error("HTTP " + response.status + ": " + path);
        return await response.json();
      } finally {
        clearTimeout(timeout);
      }
    }

    const known = new Set(notesByKey.keys());
    const coverage = read(COVERAGE, {});
    const interruptedIndex = prior?.version === VERSION && prior.state === "paused" && prior.phase === "articles";
    const canStopAtKnown = !interruptedIndex && Date.parse(coverage.cutoff || "") <= cutoff;
    if (!continuing) {
      let boundary = false;
      for (let page = 1; page <= MAX_PAGES; page++) {
        const payload = await getJSON("/api/v3/hashtags/" +
          encodeURIComponent("シロクマ文芸部") + "/notes?order=new&page=" + page);
        const items = payload.data?.notes;
        if (!Array.isArray(items)) throw new Error("ハッシュタグ一覧の形式が不正です。");
        progress.pages++;
        for (const item of items) {
          const published = Date.parse(item.publish_at || "");
          if (Number.isFinite(published) && published < cutoff) {boundary = true; break;}
          if (!Number.isFinite(published) || published > now || !item.key) continue;
          if (canStopAtKnown && known.has(item.key)) {boundary = true; break;}
          const month = monthOf(published);
          if (!stores.has(month)) continue;
          if (!known.has(item.key)) progress.newWorks++;
          notesByKey.set(item.key, {key: item.key, title: item.name || "",
            handle: item.user?.urlname || "", publishedAt: item.publish_at,
            url: item.user?.urlname ? "https://note.com/" + item.user.urlname + "/n/" + item.key : ""});
          commentOwners.set(item.key, month);
        }
        saveNotes();
        if (boundary || !items.length || payload.data?.is_last_page === true ||
            payload.data?.next_page == null) {boundary = true; break;}
      }
      if (!boundary) throw new Error("20ページ以内に収集範囲を確認できません。コメント確認を中止しました。");
      localStorage.setItem(COVERAGE, JSON.stringify({
        cutoff: new Date(cutoff).toISOString(), completedAt: new Date().toISOString()
      }));
    }
    saveNotes();
    phase = "comments";
    const notes = [...notesByKey.values()].sort((a, b) =>
      Date.parse(b.publishedAt) - Date.parse(a.publishedAt));
    const targets = notes.filter(note => {
      const published = Date.parse(note.publishedAt || "");
      if (!Number.isFinite(published) || published < cutoff || published > now) return false;
      const comment = getComment(note);
      if (Date.parse(comment?.retryAfter || "") > now) return false;
      if (comment?.commentCount > 0 && comment.firstCommentAt && comment.firstCommenter) return false;
      const checked = Date.parse(comment?.checkedAt || "");
      return !Number.isFinite(checked) || now - checked >= RECHECK_MS;
    });
    progress.commentsEligible = targets.length;
    progress.commentsSkipped = notes.length - targets.length;
    const failures = [];
    writeState({});
    for (const note of targets) {
      try {
        const payload = await getJSON("/api/v3/notes/" + note.key +
          "/note_comments?order=oldest&per_page=1");
        if (!Array.isArray(payload.data)) throw new Error("コメント一覧の形式が不正です。");
        const first = payload.data[0] || null;
        const count = payload.total_count ?? (first ? 1 : 0);
        if (count > 0 && !first) throw new Error("コメント件数と一覧が一致しません。");
        saveComment(note, {noteKey: note.key, noteTitle: note.title, authorHandle: note.handle,
          commentCount: count, firstCommenter: first?.user?.urlname || null,
          firstCommentAt: first?.created_at || null,
          isSelfComment: !!first && first.user?.urlname === note.handle,
          checkedAt: new Date().toISOString()});
        progress.commentsChecked++;
      } catch (error) {
        if (error.accessPaused) throw error;
        failures.push({key: note.key, error: String(error.message || error)});
        saveComment(note, {...getComment(note), lastError: String(error.message || error),
          lastAttemptAt: new Date().toISOString(),
          retryAfter: new Date(Date.now() + RECHECK_MS).toISOString()});
        progress.commentErrors++;
      }
      heartbeat();
      writeState({});
    }

    for (const [month, store] of stores) {
      const worksByAuthor = new Map();
      for (const note of notes) {
        if (!note.handle || monthOf(note.publishedAt) !== month) continue;
        if (!worksByAuthor.has(note.handle)) worksByAuthor.set(note.handle, []);
        worksByAuthor.get(note.handle).push(note);
      }
      const opportunities = [];
      for (const [sourceKey, owner] of commentOwners) {
        const source = notesByKey.get(sourceKey);
        const comment = stores.get(owner)?.comments[sourceKey];
        if (!source || !comment?.firstCommenter || !comment.firstCommentAt ||
            monthOf(comment.firstCommentAt) !== month ||
            comment.isSelfComment || comment.firstCommenter === source.handle) continue;
        const work = (worksByAuthor.get(comment.firstCommenter) || []).find(note =>
          Date.parse(note.publishedAt) <= Date.parse(comment.firstCommentAt));
        if (work) opportunities.push({month, handle: comment.firstCommenter,
          title: work.title, url: work.url, firstCommentAt: comment.firstCommentAt,
          commentedNoteUrl: source.url, status: "draft"});
      }
      opportunities.sort((a, b) => Date.parse(a.firstCommentAt) - Date.parse(b.firstCommentAt));
      const drafts = store.drafts.works.map(work => ({...work}));
      const seen = new Set(drafts.map(work => work.handle));
      for (const opportunity of opportunities) {
        if (seen.has(opportunity.handle)) continue;
        drafts.push(opportunity);
        seen.add(opportunity.handle);
        progress.newCandidates++;
      }
      localStorage.setItem("shirokuma_intro_drafts_" + month + "_v1",
        JSON.stringify({...store.drafts, version: 1, month,
          updatedAt: new Date().toISOString(), works: drafts}));
      if (month === MONTH) Object.assign(progress, {
        candidates: drafts.length, approved: drafts.filter(work => work.status === "approved").length,
        draft: drafts.filter(work => !work.status || work.status === "draft").length,
        excluded: drafts.filter(work => work.status === "excluded").length,
        statesPreserved: store.drafts.works.every(old => {
          const saved = drafts.find(work => work.handle === old.handle);
          return saved?.status === old.status && saved?.url === old.url;
        })
      });
    }
    return {state: failures.length ? "partial" : "success", failures};
  })().then(result => {
    writeState({...result, phase: "complete", finishedAt: new Date().toISOString()});
  }).catch(error => {
    if (error.accessPaused) {
      writeState({state: "paused", resumeAfter: error.resumeAfter,
        error: String(error.message || error), httpStatus: error.status});
      console.log("シロクマ文芸部｜アクセス制限で保留。再開予定", error.resumeAfter);
    } else {
      writeState({state: "error", error: String(error.message || error),
        finishedAt: new Date().toISOString()});
      console.error("シロクマ文芸部｜自動更新失敗", String(error.message || error));
    }
  }).finally(() => {
    const active = read(LOCK, null);
    if (active?.startedAt === startedAt) localStorage.removeItem(LOCK);
  });
  return "直近7日間のコメント確認を開始しました。取得間隔は最低3秒、アクセス制限時は30分保留します。";
})()
