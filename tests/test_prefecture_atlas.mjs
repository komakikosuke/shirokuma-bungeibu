import test from "node:test";
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {readFileSync} from "node:fs";
import {scenarioDocument} from "../prefectures/membership-preview.mjs";
const require = createRequire(import.meta.url);
const model = require("../prefectures/app.js");
const {prefectures} = JSON.parse(readFileSync(new URL("../prefectures/map.json", import.meta.url), "utf8"));
const sample = (key, handle, tags, extra = {}) => ({
  key, url: "https://note.com/" + handle + "/n/" + key, title: "京都の旅",
  publishedAt: "2026-11-24T20:00:00+09:00",
  author: {handle, name: "旅人"}, tags: [model.TAG, ...tags], ...extra
});

test("membership comparison scenarios are isolated from collected data", () => {
  const source = {articles:[{key:"one"},{key:"two"},{key:"three"}],history:[{at:"original"}]};
  const before = JSON.stringify(source);
  assert.deepEqual(scenarioDocument(source,"mixed").articles.map(a => a.isMember),[true,false,false]);
  assert.deepEqual(scenarioDocument(source,"consecutive").articles.map(a => a.isMember),[true,true,true]);
  assert.equal(JSON.stringify(source),before);
  assert.deepEqual(scenarioDocument(source,"mixed").history,[]);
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
  const first = {at: '2026-11-30T15:00:00Z', counts};
  const last = {at: '2026-11-30T18:00:00Z', counts: {...counts, '13': 2}};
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
  for (const text of ["historyDemo", "parseDebugDocument", "buildHistoryDemo", 'get("debug")']) assert.equal(runtime.includes(text), false);
});


test("members sort first, then date, and only boolean true grants the highlight", () => {
  const older = model.normalizeArticle(sample("n400", "member", ["東京都"], {publishedAt: "2026-11-20T00:00:00Z", isMember: true}), prefectures);
  const newer = model.normalizeArticle(sample("n401", "member2", ["東京都"], {isMember: true}), prefectures);
  const regular = model.normalizeArticle(sample("n402", "regular", ["東京都"], {publishedAt: "2026-11-29T00:00:00Z", isMember: "true"}), prefectures);
  assert.deepEqual(model.filterArticles([regular, older, newer], {prefecture:"13"}).map(a => a.key), ["n401","n400","n402"]);
  assert.equal(regular.isMember, false);
});
test("member check is attached after the full creator name and preview is gated by one meta flag", () => {
  const runtime = readFileSync(new URL("../prefectures/app.js", import.meta.url), "utf8");
  const page = readFileSync(new URL("../prefectures/index.html", import.meta.url), "utf8");
  assert.ok(runtime.includes('meta[name="atlas-preview-features"]'));
  assert.equal(page.includes('name="atlas-preview-features"'), false);
  assert.ok(runtime.indexOf('element("span", "article-author-name", author.name)') < runtime.indexOf('tail.append(document.createTextNode('));
  const fixture = JSON.parse(readFileSync(new URL("./fixtures/prefecture-atlas-membership-preview.json", import.meta.url), "utf8"));
  assert.throws(() => model.parseDocument(fixture, prefectures));
  assert.equal(model.parseDocument(scenarioDocument(fixture, "mixed"), prefectures).length,3);
});
