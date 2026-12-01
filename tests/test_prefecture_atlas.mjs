import test from "node:test";
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
const require = createRequire(import.meta.url);
const model = require("../prefectures/app.js");
const {prefectures} = JSON.parse(readFileSync(new URL("../prefectures/map.json", import.meta.url), "utf8"));
const sample = (key, handle, tags, extra = {}) => ({
  key, url: "https://note.com/" + handle + "/n/" + key, title: "京都の旅",
  publishedAt: "2026-11-24T20:00:00+09:00",
  author: {handle, name: "旅人"}, tags: [model.TAG, ...tags], ...extra
});


test("multiple prefectures count once globally and once in each prefecture", () => {
  const data = {version: 1, tag: model.TAG, articles: [sample("n111", "writer", ["東京都", "京都府"]), sample("n111", "writer", ["東京都", "京都府"]), sample("n222", "writer", ["北海道"])]};
  const stats = model.summarize(model.parseDocument(data, prefectures), prefectures);
  assert.equal(stats.articles, 2); assert.equal(stats.creators, 1); assert.equal(stats.prefectures, 3);
  assert.equal(stats.counts.get("13").articles.size, 1); assert.equal(stats.counts.get("26").creators.size, 1);
});
test("eligibility is derived from exact registered tags, not supplied prefecture codes", () => {
  assert.equal(model.normalizeArticle(sample("n111", "writer", ["京都旅行"], {prefectures: ["26"]}), prefectures), null);
  assert.equal(model.normalizeArticle(sample("n111", "writer", ["京都府"], {tags: ["京都府"]}), prefectures), null);
});
test("official and short prefecture tags share one code without accepting partial matches", () => {
  const article = model.normalizeArticle(sample("n111", "writer", ["東京", "東京都", "京都", "大阪", "神奈川", "北海道"]), prefectures);
  assert.deepEqual(article.prefectures, ["01", "13", "14", "26", "27"]);
  assert.equal(model.normalizeArticle(sample("n222", "writer", ["東京旅行", "北海"]), prefectures), null);
  assert.equal(model.normalizeArticle(sample("n333", "writer", [], {tags: ["東京"]}), prefectures), null);
});
test("unsafe article destinations and image URLs are rejected", () => {
  assert.equal(model.normalizeArticle(sample("n111", "writer", ["京都府"], {url: "javascript:alert(1)"}), prefectures), null);
  assert.equal(model.normalizeArticle(sample("n111", "writer", ["京都府"], {url: "https://note.com/other/n/n111"}), prefectures), null);
  const article = model.normalizeArticle(sample("n111", "writer", ["京都府"], {imageUrl: "https://st-note.com.evil.example/image.png"}), prefectures);
  assert.equal(article.imageUrl, "");
});
test("prefecture selection and chronological ordering work together", () => {
  const articles = [
    model.normalizeArticle(sample("n111", "writer", ["京都府", "旅"], {title: "京都 ＣＡＦＥ", author: {handle: "writer", name: "森のしおり"}}), prefectures),
    model.normalizeArticle(sample("n222", "other", ["東京都", "食"], {publishedAt: "2026-11-25T10:00:00+09:00"}), prefectures)
  ];
  assert.deepEqual(model.filterArticles(articles, {prefecture: "26"}).map(a => a.key), ["n111"]);
  assert.deepEqual(model.filterArticles(articles, {}).map(a => a.key), ["n222", "n111"]);
});
test("all five color intervals include their boundary values", () => {
  assert.deepEqual([0,1,4,5,9,10,19,20,100].map(model.colorLevel), [0,1,1,2,2,3,3,4,4]);
});
test("callouts show at most three populated prefectures ranked by article count with stable ties", () => {
  const articles = model.parseDocument({version: 1, tag: model.TAG, articles: [
    sample("n111", "writer", ["東京都", "神奈川県"]),
    sample("n222", "writer", ["大阪府"]),
    sample("n333", "writer", ["京都府"]),
    sample("n444", "writer", ["東京都"]),
    sample("n555", "writer", ["大阪府"])
  ]}, prefectures);
  const leaders = model.topPrefectures([...prefectures].reverse(), model.summarize(articles, prefectures));
  assert.deepEqual(leaders.map(({prefecture, count}) => [prefecture.code, count]), [["13", 2], ["27", 2], ["14", 1]]);
  assert.deepEqual(model.topPrefectures(prefectures, model.summarize([], prefectures)), []);
  const smaller = model.topPrefectures(prefectures, model.summarize(articles.slice(0, 1), prefectures));
  assert.deepEqual(smaller.map(({prefecture, count}) => [prefecture.code, count]), [["13", 1], ["14", 1]]);
});
test("map contains exactly the 47 official prefectures and usable geometry", () => {
  assert.equal(prefectures.length, 47);
  assert.deepEqual(prefectures.map(p => p.code), Array.from({length: 47}, (_, i) => String(i + 1).padStart(2, "0")));
  for (const pref of prefectures) {
    assert.match(pref.path, /^M/); assert.match(pref.path, /^[MLZ\d,.\s-]+$/);
    assert.equal(pref.point.length, 2); assert.ok(pref.point.every(Number.isFinite));
  }
});
test("initial production data is real and contains no demo records", () => {
  const data = JSON.parse(readFileSync(new URL("../data/prefecture-atlas.json", import.meta.url), "utf8"));
  assert.notEqual(data.sample, true);
  assert.doesNotThrow(() => model.parseDocument(data, prefectures));
});

test("renamed campaign tag is required in the browser model", () => {
  assert.equal(model.TAG, "記事で塗る日本地図");
  assert.ok(model.normalizeArticle(sample("n111", "writer", ["東京"]), prefectures));
  assert.equal(model.normalizeArticle(sample("n111", "writer", [], {tags: ["都道府県クリエイター図鑑", "東京"]}), prefectures), null);
});

test('history requires ordered timestamps and all 47 nonnegative counts', () => {
  const counts = Object.fromEntries(prefectures.map(p => [p.code, 0]));
  const first = {at: '2026-12-01T00:51:36Z', counts};
  const last = {at: '2026-12-01T03:48:34Z', counts: {...counts, '13': 2}};
  const data = {generatedAt: last.at, history: [first, last]};
  assert.equal(model.parseHistory(data, prefectures).length, 2);
  assert.deepEqual(model.parseHistory({...data, history: [last, first]}, prefectures), []);
  assert.deepEqual(model.parseHistory({...data, history: [{...first, counts: {...counts, '13': -1}}]}, prefectures), []);
  assert.deepEqual(model.parseHistory({...data, history: [{...first, counts: {}}]}, prefectures), []);
  assert.deepEqual(model.parseHistory({...data, generatedAt: first.at}, prefectures), []);
  assert.deepEqual(model.parseHistory({}, prefectures), []);
});




test("production feed rejects sample and preview documents", () => {
  for (const extra of [{sample: true}, {purpose: "prefecture-atlas-preview"}, {purpose: "prefecture-atlas-history-demo"}]) {
    assert.throws(() => model.parseDocument({version: 1, tag: model.TAG, articles: [], ...extra}, prefectures));
  }
});
test("production page and runtime have no debug entry or URL switch", () => {
  const page = readFileSync(new URL("../prefectures/index.html", import.meta.url), "utf8");
  const runtime = readFileSync(new URL("../prefectures/app.js", import.meta.url), "utf8");
  for (const text of ["debugNotice", "historyDemoLink", "atlas-debug-feed"]) assert.equal(page.includes(text), false);
  for (const text of ["historyDemo", "parseDebugDocument", "buildHistoryDemo", 'get("debug")', "atlas-preview-features", "membership-preview", "mountControls", "previewData"]) assert.equal(runtime.includes(text), false);
});


const firstCollectedAt = "2026-12-01T12:00:00Z";
const start = Date.parse(firstCollectedAt), hour = 3600000;
const priorityArticle = (key, extra = {}) => model.normalizeArticle(sample(key, "writer", ["東京", "京都"], {
  publishedAt: "2020-01-01T00:00:00Z", firstCollectedAt, isMember: true, ...extra
}), prefectures);

test("member priority lasts exactly 48 hours from collection, including old publications", () => {
  const member = priorityArticle("n400"), regular = priorityArticle("n401", {publishedAt: "2026-12-01T20:00:00Z", isMember: false});
  for (const now of [start + 24 * hour, start + 48 * hour - 60000, start + 48 * hour - 1]) {
    assert.equal(model.hasMemberPriority(member, now), true);
    for (const state of [{}, {prefecture:"13"}, {prefecture:"26"}]) {
      assert.deepEqual(model.filterArticles([regular, member], state, now).map(a => a.key), ["n400", "n401"]);
    }
  }
  for (const now of [start + 48 * hour, start + 49 * hour]) {
    assert.equal(model.hasMemberPriority(member, now), false);
    for (const state of [{}, {prefecture:"13"}, {prefecture:"26"}]) {
      assert.deepEqual(model.filterArticles([regular, member], state, now).map(a => a.key), ["n401", "n400"]);
    }
    assert.equal(member.isMember, true);
  }
});
test("unknown, invalid, future timestamps and nonmembers do not get priority", () => {
  for (const at of [undefined, null, "bad", "2026-02-30T12:00:00Z", "2026-12-01T12:00:00", "2026-12-05T12:00:00Z"]) {
    assert.equal(model.hasMemberPriority(priorityArticle("n400", {firstCollectedAt: at}), start + hour), false);
  }
  for (const isMember of [false, "true", 1]) {
    const article = priorityArticle("n400", {isMember});
    assert.equal(article.isMember, false);
    assert.equal(model.hasMemberPriority(article, start + hour), false);
  }
});
test("each priority group uses publication time then stable article keys", () => {
  const articles = [priorityArticle("n403"), priorityArticle("n401"), priorityArticle("n402", {publishedAt:"2021-01-01T00:00:00Z"}), priorityArticle("n404", {firstCollectedAt:null, publishedAt:"2026-12-01T12:00:00Z"})];
  assert.deepEqual(model.filterArticles(articles, {}, start + hour).map(a => a.key), ["n402","n401","n403","n404"]);
  assert.deepEqual(model.filterArticles([...articles].reverse(), {}, start + 48 * hour).map(a => a.key), ["n404","n402","n401","n403"]);
  assert.equal(model.nextPriorityExpiry(articles, start + hour), start + 48 * hour);
  assert.equal(model.nextPriorityExpiry(articles, start + 48 * hour), null);
});
test("ranking does not change article, creator, color or history totals", () => {
  const articles = [priorityArticle("n400"), priorityArticle("n401", {isMember:false})];
  const before = model.summarize(model.filterArticles(articles, {}, start + hour), prefectures);
  const after = model.summarize(model.filterArticles(articles, {}, start + 48 * hour), prefectures);
  assert.deepEqual(after, before);
  for (const code of ["13", "26"]) assert.equal(model.colorLevel(after.counts.get(code).articles.size), model.colorLevel(before.counts.get(code).articles.size));
});
test("member check stays at the end of the full creator name without production preview controls", () => {
  const runtime = readFileSync(new URL("../prefectures/app.js", import.meta.url), "utf8");
  const page = readFileSync(new URL("../prefectures/index.html", import.meta.url), "utf8");
  assert.equal(runtime.includes('meta[name="atlas-preview-features"]'), false);
  assert.equal(page.includes('name="atlas-preview-features"'), false);
  assert.ok(runtime.indexOf('element("span", "article-author-name", author.name)') < runtime.indexOf('tail.append(document.createTextNode('));
});

// Exercise the shipped rendering and expiry timer without adding a production debug mode.
async function renderPage(hash = "") {
  class Node {
    constructor(tag = "div", text = "") { this.tag = tag; this.text = text; this.children = []; this.events = {}; this.attrs = {}; this.hidden = false; }
    set textContent(text) { this.text = text; this.children = []; }
    get textContent() { return this.text + this.children.map(n => n.textContent).join(""); }
    append(...nodes) { for (const node of nodes) { if (node.parentNode) node.parentNode.children = node.parentNode.children.filter(n => n !== node); node.parentNode = this; this.children.push(node); } }
    replaceChildren(...nodes) { this.children = []; this.text = ""; this.append(...nodes); }
    setAttribute(key, value) { this.attrs[key] = value; if (key === "class") this.className = value; }
    addEventListener(type, fn) { this.events[type] = fn; }
    querySelector(selector) { return this.children.find(n => selector.startsWith(".") ? (n.className || "").split(" ").includes(selector.slice(1)) : n.tag === selector) || this.children.map(n => n.querySelector(selector)).find(Boolean); }
  }
  const nodes = new Map(), timers = new Map(), events = {}, docEvents = {};
  let now = start + 48 * hour - 1000, timerId = 0;
  const document = {
    hidden: false, getElementById(id) { if (!nodes.has(id)) nodes.set(id, new Node()); return nodes.get(id); },
    createElement: tag => new Node(tag), createElementNS: (_, tag) => new Node(tag), createTextNode: text => new Node("#text", text),
    querySelector: () => null, querySelectorAll: () => [], addEventListener: (type, fn) => { docEvents[type] = fn; }
  };
  const data = {version:1, tag:model.TAG, articles:[priorityArticle("n400"), priorityArticle("n401", {isMember:false, publishedAt:"2026-12-01T20:00:00Z"})]};
  runInNewContext(readFileSync(new URL("../prefectures/app.js", import.meta.url), "utf8"), {
    document, window:{addEventListener:(type, fn) => { events[type] = fn; }},
    Date:class extends Date { static now() { return now; } }, URL, URLSearchParams, AbortController, Intl,
    location:{hostname:"test",pathname:"/prefectures/",search:"",hash}, history:{replaceState() {}},
    matchMedia:() => ({matches:false}), cancelAnimationFrame() {},
    setTimeout(fn, delay) { timers.set(++timerId, {fn, delay}); return timerId; }, clearTimeout(id) { timers.delete(id); },
    fetch:async url => ({ok:true,json:async () => url === "./map.json" ? {version:1,viewBox:"0 0 1000 600",prefectures} : data}),
    console
  });
  for (let i = 0; i < 20; i++) await Promise.resolve();
  return {document,nodes,timers,events,docEvents,setNow:value => { now = value; }};
}
for (const hash of ["", "#pref=13", "#pref=26"]) {
  test("open page expires priority and retains member decorations: " + (hash || "national"), async () => {
    const page = await renderPage(hash), list = page.nodes.get("resultsList");
    const titles = () => list.children.map(n => n.querySelector("h3").textContent);
    const urls = () => list.children.map(n => n.querySelector(".article-body").href);
    assert.match(urls()[0], /n400$/);
    const timer = [...page.timers.values()].find(t => t.delay === 1000);
    assert.ok(timer, "expiry schedules a render at the 48h boundary");
    page.setNow(start + 48 * hour); timer.fn();
    assert.match(urls()[0], /n401$/); assert.equal(titles().length, 2);
    const member = list.children[1];
    assert.ok(member.className.includes("is-member"));
    assert.ok(member.querySelector(".member-ribbon")); assert.ok(member.querySelector(".member-check"));
    assert.equal(page.nodes.get("articleTotal").textContent, "2");
  });
}
test("a backgrounded page rechecks actual time on return and preserves the selected prefecture", async () => {
  const page = await renderPage("#pref=26");
  page.document.hidden = true; page.docEvents.visibilitychange();
  assert.equal(page.timers.size, 0);
  page.setNow(start + 48 * hour + 5000); page.document.hidden = false; page.docEvents.visibilitychange();
  assert.match(page.nodes.get("resultsList").children[0].querySelector(".article-body").href, /n401$/);
  assert.equal(page.nodes.get("resultsTitle").textContent, "京都府");
  page.events.pageshow(); page.events.focus();
  assert.equal(page.timers.size, 0);
});


test("history playback starts at December 1 09:51 JST without changing saved frames", () => {
  const counts = Object.fromEntries(prefectures.map(p => [p.code, 0]));
  const empty = at => ({at, counts: {...counts}});
  const old = [empty("2026-11-30T15:00:00Z"), empty("2026-11-30T15:47:18Z"), empty("2026-11-30T18:48:01Z"), empty("2026-11-30T21:54:58Z")];
  const first = empty("2026-12-01T00:51:36Z");
  const added = {at:"2026-12-01T03:48:34Z", counts:{...counts, "13":1}};
  const unchanged = {...added, at:"2026-12-01T06:52:38Z"};
  const removed = empty("2026-12-01T09:49:16Z");
  const data = {generatedAt:removed.at, history:[...old, first, added, unchanged, removed]};
  const before = JSON.stringify(data);
  assert.deepEqual(model.parseHistory(data, prefectures), [first, added, unchanged, removed]);
  assert.equal(JSON.stringify(data), before);
  assert.deepEqual(model.parseHistory({generatedAt:old.at(-1).at, history:old}, prefectures), []);
});
