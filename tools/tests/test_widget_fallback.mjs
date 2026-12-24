// Tests for the embeddable price card (widget.html).
// Run: node tools/tests/test_widget_fallback.mjs
// The card is read by third-party sites, so when the live API is down it must show the last
// published quote from data/price.json labelled "not live" — never a silent error or a stale number.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {dirname, join} from 'node:path';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const html = readFileSync(join(ROOT, 'widget.html'), 'utf8');
const script = html.slice(html.indexOf('<script>') + 8, html.indexOf('</script>'));

function run(fetchImpl){
  const els = {};
  for (const id of ['p65','p131','save','stamp','low24','win']) {
    els[id] = {id, innerHTML:'', textContent:'', className:'', title:''};
  }
  const document = {getElementById: id => els[id]};
  const ctx = {document, fetch: fetchImpl, setTimeout:(f)=>f(), Date, Math, Number, String, Object, Promise, Error, JSON};
  vm.createContext(ctx);
  vm.runInContext(script, ctx);
  return new Promise(r => setTimeout(() => r(els), 30));
}

const json = (o) => Promise.resolve({ok:true, json:() => Promise.resolve(o)});
const dead = () => Promise.reject(new Error('network down'));
const PRICE = JSON.parse(readFileSync(join(ROOT, 'data', 'price.json'), 'utf8'));
const now = new Date().toISOString();
const FRESH = {...PRICE, stale:false, age_seconds:0, quote_at: now, quotes: PRICE.quotes.map(q => ({...q, quotedAt: now}))};
const LAST_PRICE = PRICE.quotes.find(q => q.energy === 65000).priceTrx.toFixed(2);
const fb = (over={}) => Promise.resolve({ok:true, json:() => Promise.resolve({...FRESH, ...over})});

// 1. live API answers: card shows the live quote and says live, no fallback fetch
{
  const asked = [];
  const f = (u) => { asked.push(String(u));
    if (String(u).includes('/rate?energy=65000')) return json({ok:true, priceTrx:'1.1535', quotedAt:'2026-12-24T05:15:14Z'});
    if (String(u).includes('/rate?energy=131000')) return json({ok:true, priceTrx:'2.3349', quotedAt:'2026-12-24T05:15:14Z'});
    if (String(u).includes('price-history')) return json({ok:true, points:[{time:'2026-12-24T05:00:00Z', priceTrx:1.1535, basis:'quote'}]});
    throw new Error('unexpected ' + u);
  };
  const els = await run(f);
  assert.equal(els.stamp.textContent, 'live 05:15 UTC');
  assert.equal(els.p65.innerHTML, '1.15 TRX<small>/ 65k</small>');
  assert.ok(!asked.some(u => u.includes('price.json')), 'must not fetch the fallback when live works');
}

// 2. API rejects: fallback values, the timestamp, and the words "not live"
{
  const els = await run((u) => String(u).includes('price.json') ? fb() : dead());
  assert.equal(els.p65.innerHTML, `${LAST_PRICE} TRX<small>/ 65k</small>`);
  assert.match(els.stamp.textContent, /last quote \d\d:\d\d UTC · not live/);
  assert.ok(!els.stamp.textContent.includes('stale'), 'a fresh fallback is not called stale');
  assert.equal(els.stamp.className, 'stamp stale');
  assert.match(els.stamp.title, /did not answer/);
}

// 3. API answers 200 but ok:false (the real outage shape): same fallback path
{
  const els = await run((u) => String(u).includes('price.json') ? fb() : json({ok:false, error:'relayer unavailable'}));
  assert.match(els.stamp.textContent, /not live/);
}

// 4. fallback older than stale_after_seconds, or flagged stale: says stale, never pretends to be live
{
  const old = new Date(Date.now() - 5 * 3600 * 1000).toISOString();
  const els = await run((u) => String(u).includes('price.json')
    ? fb({quote_at: old, quotes: PRICE.quotes.map(q => ({...q, quotedAt: old}))}) : dead());
  assert.match(els.stamp.textContent, /not live · stale/);
  assert.equal(els.stamp.className, 'stamp err');
  const flagged = await run((u) => String(u).includes('price.json') ? fb({stale:true}) : dead());
  assert.match(flagged.stamp.textContent, /stale/);
}

// 5. nothing answers at all: an honest error and a link, no invented number
{
  const els = await run(() => dead());
  assert.ok(els.stamp.innerHTML.includes('live price feed unavailable'));
  assert.equal(els.p65.innerHTML, '', 'price cells stay as the page shipped them (—), nothing invented');
  assert.equal(els.p131.textContent, '');
}

console.log('widget fallback: 5/5 checks passed');
