import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const read = path => fs.readFileSync(root + path, 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
async function activity(initialCount) {
  const state = { count: initialCount, requests: 0, fail: false };
  const events = {}, timers = [];
  const badges = ['部室に入る'].map(label => {
    const link = { dataset: { roomLabel: label }, attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } };
    return { textContent: '', hidden: true, closest: () => link, link };
  });
  const document = { hidden: false, querySelectorAll: () => badges, addEventListener: (name, fn) => events[name] = fn };
  const context = vm.createContext({
    document, window: { addEventListener: (name, fn) => events[name] = fn }, AbortController,
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: (fn, ms) => timers.push({ fn, ms }),
    fetch: async (url, options) => {
      state.requests++;
      assert.equal(url, 'https://shirokuma-writing-room.komakikosuke.chatgpt.site/api/room/activity');
      assert.equal(options.credentials, 'omit');
      assert.equal(options.cache, 'no-store');
      if (state.fail) throw Error('offline');
      return { ok: true, json: async () => ({ count: state.count }) };
    }
  });
  vm.runInContext(read('home/room-activity.js'), context);
  await flush();
  return { state, events, timers, badges, document };
}
test('activity is displayed in the room banner and refreshes every 30 seconds', async () => {
  const env = await activity(7);
  assert.equal(env.timers[0].ms, 30000);
  for (const badge of env.badges) {
    assert.equal(badge.textContent, '7人が活動中');
    assert.equal(badge.hidden, false);
    assert.match(badge.link.attributes['aria-label'], /（7人が活動中）$/);
  }
  env.state.count = 12;
  await env.timers[0].fn();
  assert.ok(env.badges.every(badge => badge.textContent === '12人が活動中'));
});
test('zero, invalid counts and network failures hide activity instead of showing stale numbers', async () => {
  const env = await activity(3);
  for (const count of [0, -1, '5', 1.5]) {
    env.state.count = count;
    await env.timers[0].fn();
    assert.ok(env.badges.every(badge => badge.hidden));
  }
  env.state.count = 4;
  await env.timers[0].fn();
  assert.ok(env.badges.every(badge => !badge.hidden));
  env.state.fail = true;
  await env.timers[0].fn();
  assert.ok(env.badges.every(badge => badge.hidden));
});
test('hidden pages pause activity requests and resume when visible or restored', async () => {
  const env = await activity(1);
  env.document.hidden = true;
  await env.timers[0].fn();
  assert.equal(env.state.requests, 1);
  env.document.hidden = false;
  env.events.visibilitychange();
  await flush();
  assert.equal(env.state.requests, 2);
  await env.events.pageshow();
  assert.equal(env.state.requests, 3);
});
test('the homepage links to dedicated pages and has a scheduled or published map entrance', () => {
  const html = read('index.html');
  assert.equal((html.match(/<article class="content-card/g) || []).length, 4);
  assert.match(html, /href="\.\/featured\/"/);
  assert.match(html, /id="endrollEntry" aria-disabled="true" tabindex="-1"/);
  assert.equal((html.match(/data-room-activity hidden/g) || []).length, 1);
  assert.doesNotMatch(html.slice(html.indexOf('<header'), html.indexOf('</header>')), /みんなの部室|data-room-activity/);
  const mapCard = html.match(/<article\b[^>]*aria-labelledby="mapTitle"[\s\S]*?<\/article>/)?.[0];
  assert.ok(mapCard);
  if (mapCard.includes('data-launch-at=')) {
    assert.match(mapCard, /COMING SOON/);
    assert.match(mapCard, /id="mapEntry" data-launch-at="2026-12-01T20:00:00\+09:00" aria-disabled="true" tabindex="-1"/);
    assert.doesNotMatch(mapCard, /<a\b[^>]*\bhref=/);
  } else {
    assert.match(mapCard, /id="mapEntry" href="\.\/prefectures\/"/);
    assert.match(mapCard, /id="mapEntryLabel">日本地図を見る<\/span>/);
    assert.doesNotMatch(mapCard, /COMING SOON|coming-soon|coming-label|aria-disabled|tabindex/);
  }
  assert.doesNotMatch(html, /weeklyTopic|heroBook|bookshelf/);
});
function mapLaunch(now, launchAt = '2026-12-01T20:00:00+09:00') {
  const state = { now: Date.parse(now) };
  const events = {}, timers = new Map();
  let nextTimer = 0;
  const cardClasses = new Set(['content-card', 'coming-soon']);
  const buttonClasses = new Set(['card-button', 'coming-label']);
  const entry = {
    dataset: { launchAt }, attributes: { 'aria-disabled': 'true', tabindex: '-1' },
    hasAttribute(name) { return Object.hasOwn(this.attributes, name); },
    removeAttribute(name) { delete this.attributes[name]; },
    closest: () => ({ classList: { remove: name => cardClasses.delete(name) } })
  };
  const nodes = {
    mapEntry: entry,
    mapEntryButton: { classList: { remove: name => buttonClasses.delete(name) } },
    mapEntryLabel: { textContent: 'COMING SOON' }
  };
  const eventTarget = {
    addEventListener: (name, fn) => events[name] = fn,
    removeEventListener: name => delete events[name]
  };
  const context = vm.createContext({
    document: { getElementById: id => nodes[id], ...eventTarget }, window: eventTarget,
    Date: { parse: Date.parse, now: () => state.now },
    setTimeout: (fn, ms) => { const id = ++nextTimer; timers.set(id, { fn, ms }); return id; },
    clearTimeout: id => timers.delete(id)
  });
  const source = read('home/app.js');
  vm.runInContext(source.slice(0, source.lastIndexOf('loadHashtagCount();')), context);
  vm.runInContext('scheduleMapLaunch()', context);
  return { state, events, timers, entry, nodes, cardClasses, buttonClasses };
}
test('the map becomes a normal link exactly at 20:00 Japan time on an already open page', () => {
  const env = mapLaunch('2026-12-01T10:59:59Z');
  assert.equal(env.entry.href, undefined);
  assert.equal(env.nodes.mapEntryLabel.textContent, 'COMING SOON');
  assert.equal(env.entry.attributes.tabindex, '-1');
  assert.ok(env.cardClasses.has('coming-soon'));
  const timer = [...env.timers.values()][0];
  assert.equal(timer.ms, 1000);
  env.state.now += 1000;
  timer.fn();
  assert.equal(env.entry.href, './prefectures/');
  assert.equal(env.nodes.mapEntryLabel.textContent, '日本地図を見る');
  assert.equal(env.entry.attributes['aria-disabled'], undefined);
  assert.equal(env.entry.attributes.tabindex, undefined);
  assert.ok(!env.cardClasses.has('coming-soon'));
  assert.ok(!env.buttonClasses.has('coming-label'));
  assert.equal(env.timers.size, 0);
  assert.deepEqual(Object.keys(env.events), []);
});
test('the map is active for later visits and after a sleeping tab is restored', () => {
  for (const now of ['2026-12-01T20:00:00+09:00', '2026-12-02T00:00:00Z']) {
    const env = mapLaunch(now);
    assert.equal(env.entry.href, './prefectures/');
    assert.equal(env.timers.size, 0);
  }
  for (const event of ['visibilitychange', 'pageshow']) {
    const env = mapLaunch('2026-12-01T09:00:00Z');
    assert.equal([...env.timers.values()][0].ms, 60000);
    env.state.now = Date.parse('2026-12-01T11:01:00Z');
    env.events[event]();
    assert.equal(env.entry.href, './prefectures/');
    assert.equal(env.timers.size, 0);
  }
});
test('an invalid launch timestamp keeps the map disabled', () => {
  const env = mapLaunch('2026-12-01T11:01:00Z', 'invalid');
  assert.equal(env.entry.href, undefined);
  assert.equal(env.entry.attributes['aria-disabled'], 'true');
  assert.equal(env.timers.size, 0);
});
test('the credits entrance activates only for a confirmed published roll', async () => {
  async function check(data, ok = true) {
    const nodes = Object.fromEntries(['endrollEntry', 'endrollEntryLabel', 'endrollEntryStatus'].map(id => [id, {
      textContent: '準備中', hidden: true, attributes: { 'aria-disabled': 'true', tabindex: '-1' },
      removeAttribute(name) { delete this.attributes[name]; },
      setAttribute(name, value) { this.attributes[name] = value; }
    }]));
    const context = vm.createContext({
      document: { getElementById: id => nodes[id] },
      fetch: async () => ({ ok, status: ok ? 200 : 503, json: async () => data }),
      console: { info() {} }
    });
    const source = read('home/app.js');
    vm.runInContext(source.slice(0, source.lastIndexOf('loadHashtagCount();')), context);
    await vm.runInContext('loadEndrollStatus()', context);
    return nodes;
  }
  const published = await check({ version: 1, status: 'ready', workCount: 117 });
  assert.equal(published.endrollEntry.href, './twenty-credits/');
  assert.equal(published.endrollEntry.attributes['aria-disabled'], undefined);
  assert.equal(published.endrollEntryLabel.textContent, 'エンドロールを見る');
  for (const [data, ok] of [[{ version: 1, status: 'empty', workCount: 0 }, true], [{}, true], [null, false]]) {
    const nodes = await check(data, ok);
    assert.equal(nodes.endrollEntry.href, undefined);
    assert.equal(nodes.endrollEntry.attributes['aria-disabled'], 'true');
  }
});
