// Preview-only module. Removing atlas-preview-features disables every control and fixture.
let fixture;
const scenarios = new Set(['mixed', 'consecutive', 'live']);
export function scenarioDocument(source, mode) {
  if (!['mixed', 'consecutive'].includes(mode)) throw Error('Unknown preview scenario');
  const {previewOnly, ...document} = source;
  return {...document, history: [], articles: source.articles.map((article, index) => ({
    ...article, isMember: mode === 'consecutive' || index === 0,
  }))};
}
function currentMode() {
  const value = new URLSearchParams(location.search).get('memberPreview') || 'mixed';
  return scenarios.has(value) ? value : 'mixed';
}
export async function readDocument(getJson) {
  if (currentMode() === 'live') return null;
  fixture = await getJson('../data/prefecture-atlas-membership-preview.json');
  return scenarioDocument(fixture, currentMode());
}
export function mountControls({showDocument}) {
  document.getElementById('membershipPreviewControls')?.remove();
  const bar = document.createElement('section'); bar.id = 'membershipPreviewControls';
  bar.setAttribute('aria-label', 'メンバー表示の確認');
  bar.style.cssText = 'border:1px dashed #8bbbc7;border-radius:10px;padding:12px 16px;margin-bottom:20px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;color:#346b80;font:14px/1.6 sans-serif;background:#fff';
  const label = document.createElement('label'); label.textContent = '表示確認 '; label.htmlFor = 'membershipPreviewScenario';
  const select = document.createElement('select'); select.id = 'membershipPreviewScenario';
  select.style.cssText = 'padding:8px;max-width:100%;border:1px solid #b8d8e0;border-radius:6px;background:#fff;color:#214f63;font:inherit';
  for (const [value, text] of [['mixed','メンバー＋一般'],['consecutive','メンバーが連続'],['live','実際の掲載データ']]) {
    const option = document.createElement('option'); option.value = value; option.textContent = text; select.append(option);
  }
  select.value = currentMode();
  select.addEventListener('change', () => {
    const url = new URL(location.href); url.searchParams.set('memberPreview', select.value); url.hash = 'pref=13';
    location.assign(url.href);
  });
  bar.append(label, select);
  document.querySelector('main').prepend(bar);
  if (fixture && currentMode() !== 'live') showDocument(scenarioDocument(fixture, currentMode()));
}
