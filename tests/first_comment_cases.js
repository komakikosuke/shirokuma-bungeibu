globalThis.firstCommentCases = function (source, retrySource, resultSource) {
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  function harness(now = '2026-11-29T13:00:00+09:00') {
    let clock = Date.parse(now), serial = 0;
    const timers = new Map(), values = new Map(), responses = [], calls = [];
    const NativeDate = Date;
    class FakeDate extends NativeDate {
      constructor(...args) { super(...(args.length ? args : [clock])); }
      static now() { return clock; }
    }
    const storage = {getItem: key => values.has(key) ? values.get(key) : null,
      setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key)};
    const timeout = (fn, ms) => { const id = ++serial; timers.set(id, {at: clock + ms, fn}); return id; };
    class Controller { constructor() { this.signal = {}; } abort() { this.signal.aborted = true; } }
    const fetch = async path => {
      calls.push({at: clock, path});
      if (!responses.length) throw new Error('Unexpected mocked request: ' + path);
      const next = responses.shift();
      const status = typeof next === 'number' ? next : 200;
      return {status, ok: status >= 200 && status < 300,
        json: async () => typeof next === 'number' ? {} : next};
    };
    const evaluate = code => new Function('Date', 'Intl', 'localStorage', 'location', 'fetch',
      'setTimeout', 'clearTimeout', 'AbortController', 'console', 'return ' + code)(
        FakeDate, Intl, storage, {hostname: 'note.com'}, fetch, timeout,
        id => timers.delete(id), Controller, {log() {}, error() {}});
    const get = key => JSON.parse(storage.getItem(key) || 'null');
    const put = (key, value) => storage.setItem(key, JSON.stringify(value));
    function seed(month, notes, comments = {}, drafts = []) {
      put('shirokuma_notes_' + month + '_v1', {month, works: notes});
      put('shirokuma_first_comments_' + month + '_v1', comments);
      put('shirokuma_intro_drafts_' + month + '_v1', {version: 1, month, works: drafts});
    }
    async function finish() {
      for (let i = 0; i < 5000; i++) {
        for (let j = 0; j < 25; j++) await Promise.resolve();
        const state = get('shirokuma_last_run_v1');
        if (state && state.state !== 'running') return state;
        if (!timers.size) throw new Error('Mock run stalled: ' + JSON.stringify(state));
        const next = Math.min(...[...timers.values()].map(timer => timer.at));
        clock = Math.max(clock, next);
        for (const [id, timer] of [...timers]) if (timer.at <= clock) {
          timers.delete(id); timer.fn();
        }
      }
      throw new Error('Mock run exceeded timer budget');
    }
    return {calls, responses, seed, get, put, evaluate, start: () => evaluate(source),
      retry: () => evaluate(retrySource), result: () => evaluate(resultSource), finish,
      advance: ms => {clock += ms;}, now: () => clock};
  }
  const note = (key, publishedAt, handle = 'writer') => ({key, publishedAt, handle,
    title: key, url: 'https://note.com/' + handle + '/n/' + key});
  const end = () => ({data: {notes: [], next_page: null}});
  const noComments = () => ({data: [], total_count: 0});
  return {
    async 'only seven-day articles are queried; old index and approvals survive'() {
      const h = harness();
      const approved = {handle: 'approved', status: 'approved', url: 'https://note.com/approved/n/nkeep'};
      h.seed('2026-11', [note('nold', '2026-11-01T12:00:00+09:00'),
        note('nedge', '2026-11-22T13:00:00+09:00'), note('nnew', '2026-11-29T12:00:00+09:00'),
        note('nfuture', '2026-11-29T13:00:01+09:00'), note('ninvalid', 'invalid')], {}, [approved]);
      h.responses.push(end(), noComments(), noComments());
      h.start(); const saved = await h.finish();
      check(saved.state === 'success', 'collection must finish successfully');
      check(h.calls.length === 3, 'one hashtag page and exactly two comment requests');
      check(!h.calls.some(call => /nold|nfuture|ninvalid/.test(call.path)), 'excluded articles must never be requested');
      for (let i = 1; i < h.calls.length; i++) check(h.calls[i].at - h.calls[i - 1].at >= 3000, 'all requests need three-second spacing');
      check(h.get('shirokuma_notes_2026-11_v1').works.length === 5, 'older article index must be retained');
      check(JSON.stringify(h.get('shirokuma_intro_drafts_2026-11_v1').works[0]) === JSON.stringify(approved), 'approval must survive');
    },
    async '403 pauses immediately; manual retries wait thirty minutes; success is not repeated'() {
      const h = harness();
      h.seed('2026-11', [note('nnew', '2026-11-29T12:00:00+09:00'),
        note('nnext', '2026-11-28T12:00:00+09:00'), note('nlast', '2026-11-27T12:00:00+09:00')]);
      h.responses.push(end(), noComments(), 403);
      h.start(); let saved = await h.finish();
      check(saved.state === 'paused' && h.calls.length === 3, '403 must stop the entire run');
      check(Date.parse(saved.resumeAfter) - h.now() === 1800000, 'cooldown must be thirty minutes');
      check(h.result().includes('自動再開予定'), 'status view needs the resume time');
      const count = h.calls.length;
      h.start(); check(h.calls.length === count, 'manual execution cannot bypass cooldown');
      h.advance(1799999); check(h.retry() === 'WAIT', 'retry must wait until due');
      h.advance(1); check(h.retry() === 'RESUME', 'retry becomes due at thirty minutes');
      h.responses.push(noComments(), noComments());
      h.start(); saved = await h.finish();
      check(saved.state === 'success' && h.calls.length === count + 2, 'resume should finish remaining two articles');
      check(h.calls.slice(count).every(call => !call.path.includes('/nnew/')), 'completed checks must not be repeated');
      check(h.retry() === 'SYNC' && h.retry() === 'WAIT', 'completion publication is requested once');
    },
    async '429 on the article index also pauses; a repeated limit extends cooldown'() {
      const h = harness(); h.seed('2026-11', []); h.responses.push(429);
      h.start(); let saved = await h.finish();
      check(saved.state === 'paused' && saved.phase === 'articles', 'index restriction must pause globally');
      const first = Date.parse(saved.resumeAfter);
      h.advance(1800000); h.responses.push(429); h.start(); saved = await h.finish();
      check(Date.parse(saved.resumeAfter) - first === 1800000, 'a new restriction needs a fresh full cooldown');
      check(h.calls.length === 2, 'no immediate retries are allowed');
    },
    async 'cross-month seven-day lookup retains older works for feature selection'() {
      const h = harness('2026-12-02T12:00:00+09:00');
      const older = note('nolderwork', '2026-11-10T12:00:00+09:00', 'commenter');
      h.seed('2026-11', [older, note('nsource', '2026-11-30T12:00:00+09:00', 'other')]);
      h.seed('2026-12', []);
      h.responses.push(end(), {data: [{user: {urlname: 'commenter'}, created_at: '2026-11-30T13:00:00+09:00'}], total_count: 1});
      h.start(); const saved = await h.finish();
      check(saved.state === 'success' && h.calls.length === 2, 'only the recent source needs a comment request');
      check(h.get('shirokuma_intro_drafts_2026-11_v1').works[0].url === older.url, 'featured publication window must stay monthly');
    },
    async 'interrupted index must not skip a page when a new article is already saved'() {
      const h = harness(); h.seed('2026-11', []);
      h.put('shirokuma_comment_index_coverage_v2', {cutoff: '2026-11-21T00:00:00Z'});
      const row = {key: 'nfresh', publish_at: '2026-11-29T12:00:00+09:00', user: {urlname: 'writer'}, name: 'fresh'};
      h.responses.push({data: {notes: [row], next_page: 2}}, 403);
      h.start(); let saved = await h.finish(); check(saved.state === 'paused', 'setup restriction');
      h.advance(1800000);
      h.responses.push({data: {notes: [row], next_page: 2}}, end(), noComments());
      h.start(); saved = await h.finish();
      check(saved.state === 'success', 'resumed index must finish');
      check(h.calls.filter(call => call.path.includes('page=2')).length === 2, 'page two must be retried after the pause');
    },
    async 'already running collection is not duplicated and legacy state is not auto-run'() {
      const h = harness(); h.seed('2026-11', []);
      h.put('shirokuma_last_run_v1', {state: 'running', startedAt: '2026-11-29T03:00:00Z'});
      check(h.retry() === 'WAIT' && h.calls.length === 0, 'installing retry must not start the old run');
      h.responses.push(end()); h.start(); h.start(); await h.finish();
      check(h.calls.length === 1, 'the active lock must prevent overlap');
    }
  };
};
