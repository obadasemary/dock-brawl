import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const PUBLIC = fileURLToPath(new URL('../public/', import.meta.url));
const TYPES = { '.html': 'text/html', '.json': 'application/json', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png' };
const STUCK_LIMIT = 8;
const MATCH_LIMIT = 600;

const server = createServer(async (req, res) => {
  const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
  const file = join(PUBLIC, path.endsWith('/') ? `${path}index.html` : path);
  try {
    const body = await readFile(file);
    res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream' });
    res.end(body);
  } catch {
    res.writeHead(404);
    res.end();
  }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const url = `http://127.0.0.1:${server.address().port}/`;

const problems = [];
const browser = await chromium.launch();
let failed = false;
try {
  const page = await browser.newPage();
  await page.route('https://static.cloudflareinsights.com/**', r => { problems.push(`analytics beacon requested off the live host: ${r.request().url()}`); r.fulfill({ status: 204 }); });
  page.on('console', m => { if (m.type() === 'error') problems.push(`console error: ${m.text()}`); });
  page.on('pageerror', e => problems.push(`page error: ${e.message}`));
  page.on('requestfailed', r => problems.push(`request failed: ${r.url()} ${r.failure()?.errorText}`));
  page.on('response', r => { if (r.status() >= 400 && !r.url().endsWith('/favicon.ico')) problems.push(`HTTP ${r.status()}: ${r.url()}`); });

  await page.goto(url, { waitUntil: 'load' });
  await page.waitForFunction(() => phase === 'select' && ENTRIES.length > 0, null, { timeout: 15000 });
  await page.waitForTimeout(500);
  assertClean('page load and live select screen');

  const statProblems = await page.evaluate(() => {
    const R = { power: [0, 1], maxHp: [92, 108], dmgM: [0.92, 1.08], skill: [0.44, 0.58], aggr: [0.58, 0.76], meterM: [0.9, 1.1], spd: [0.9, 1.1] };
    const out = [];
    for (const e of ENTRIES) for (const [k, [lo, hi]] of Object.entries(R)) {
      const v = e.stats[k];
      if (typeof v !== 'number' || !Number.isFinite(v) || v < lo - 1e-9 || v > hi + 1e-9) out.push(`${e.key}.${k}=${v} outside ${lo}..${hi}`);
    }
    return out;
  });
  if (statProblems.length) throw new Error(`derived stats out of range:\n  ${statProblems.join('\n  ')}`);
  console.log(`stats OK for ${await page.evaluate(() => ENTRIES.length)} entries`);

  await page.evaluate(() => {
    window.requestAnimationFrame = () => 0;
    window.__render = render;
    render = () => {};
    hud = () => {};
  });

  if (await histCount(page) !== 0) throw new Error('history should start empty');
  await page.click('.modes button[data-m="fair"]');
  await page.click('#go');
  await runMatch(page, 'match 1: fair fight, default picks');
  await checkHistory(page, 1);

  await page.click('#btn');
  await runMatch(page, 'match 2: rematch');
  await checkHistory(page, 2);

  await page.click('#btn2');
  await page.evaluate(n => ff(n), 60 * 4);
  const ph = await page.evaluate(() => phase);
  if (ph !== 'select') throw new Error(`"Change fighters" should return to select, phase is ${ph}`);
  await page.click('.modes button[data-m="bench"]');
  const cards = await page.locator('#grid .card').count();
  await page.fill('#q', 'zzzz-no-such-model');
  if (await page.locator('#grid .card').count() !== 0) throw new Error('search did not filter the grid');
  await page.fill('#q', 'xiaomi');
  if (await page.locator('#grid .card').count() !== 2) throw new Error('searching by lab "xiaomi" should show its two models');
  await page.fill('#q', '');
  if (await page.locator('#grid .card').count() !== cards) throw new Error('clearing the search did not restore the grid');
  await page.evaluate(() => cfgOpen());
  await page.focus('#vol');
  await page.keyboard.press('Escape');
  if (!(await page.evaluate(() => cfg.hidden))) throw new Error('Escape on the volume slider should close Settings');
  const picks = page.locator('#grid .eff button:not([disabled])');
  const n = await picks.count();
  if (n < 2) throw new Error(`only ${n} selectable fighters`);
  await page.click('#pk0');
  await picks.nth(n - 1).click();
  await picks.nth(0).click();
  const chosen = await page.evaluate(() => [MODE, PICK.map(p => p && p.key)]);
  console.log(`picked ${chosen[1].join(' vs ')} in ${chosen[0]} mode`);
  if (chosen[0] !== 'bench' || !chosen[1][0] || !chosen[1][1]) throw new Error(`selection failed: ${JSON.stringify(chosen)}`);
  await page.click('#go');
  await runMatch(page, 'match 3: benchmark mode, new picks');
  await checkHistory(page, 3);
  const top = await page.evaluate(() => { const m = histLoad()[0]; return [m.mode, m.f.map(f => f.key)]; });
  if (top[0] !== 'bench' || top[1].join() !== chosen[1].join()) throw new Error(`latest history entry is ${JSON.stringify(top)}, expected bench ${chosen[1]}`);

  await checkHome(page);
  await checkPausedRender(page);
  await checkCamera(page);

  await checkLanguages(page);
  await checkHistoryCapAndClear(page);
  await checkHistoryRobustness(page);
  await checkAnalytics();
  await checkMobile(browser);
} catch (e) {
  failed = true;
  console.error(`FAIL: ${e.message}`);
} finally {
  await browser.close();
  server.close();
}

if (problems.length) {
  failed = true;
  console.error(`FAIL: ${problems.length} browser error(s):\n  ${problems.join('\n  ')}`);
}
if (failed) process.exit(1);
console.log('smoke test passed');

function histCount(page) {
  return page.evaluate(() => histLoad().length);
}

async function checkHistory(page, want) {
  const r = await page.evaluate(() => {
    const out = [], M = histLoad();
    for (const m of M) {
      const id = m.id, w = m.winner, R = m.rounds;
      if (![0, 1].includes(w)) out.push(`${id}: winner ${w}`);
      if (m.score[w] !== 2 || m.score[1 - w] > 1) out.push(`${id}: score ${m.score} with winner ${w}`);
      if (R.length !== m.score[0] + m.score[1]) out.push(`${id}: ${R.length} rounds for score ${m.score}`);
      for (const i of [0, 1]) if (R.filter(r => r.w === i).length !== m.score[i]) out.push(`${id}: round winners disagree with score for side ${i}`);
      if (R[R.length - 1].w !== w) out.push(`${id}: last round won by ${R[R.length - 1].w}, match by ${w}`);
      R.forEach((r, n) => {
        if (!r.fin || r.fin.by !== r.w) out.push(`${id}: round ${n + 1} finisher ${JSON.stringify(r.fin)} vs winner ${r.w}`);
        if (r.hp[1 - r.w] !== 0) out.push(`${id}: round ${n + 1} loser has ${r.hp[1 - r.w]} HP`);
        if (!(r.hp[r.w] > 0)) out.push(`${id}: round ${n + 1} winner has ${r.hp[r.w]} HP`);
        if (!(r.dur > 0 && r.dur < 600)) out.push(`${id}: round ${n + 1} lasted ${r.dur}s`);
      });
      if (Math.abs(m.dur - R.reduce((a, r) => a + r.dur, 0)) > 0.05) out.push(`${id}: duration ${m.dur} != sum of rounds`);
      m.f.forEach((f, i) => {
        const lost = R.reduce((a, r) => a + (m.f[1 - i].maxHp - r.hp[1 - i]), 0);
        if (Math.abs(lost - f.dmg) > 0.05) out.push(`${id}: side ${i} dealt ${f.dmg} but opponent lost ${lost.toFixed(2)} HP`);
        for (const k of ['hits', 'blocked', 'whiffs', 'combo', 'specials', 'kd', 'counters']) if (!Number.isInteger(f[k]) || f[k] < 0) out.push(`${id}: side ${i} ${k}=${f[k]}`);
        if (f.hits < 1 || f.combo > f.hits || f.counters > f.hits) out.push(`${id}: side ${i} hits ${f.hits} combo ${f.combo} counters ${f.counters}`);
        const wh = Object.values(f.wHits).reduce((a, b) => a + b, 0);
        if (wh > f.hits) out.push(`${id}: side ${i} weapon hits ${wh} > hits ${f.hits}`);
        for (const k of [...Object.keys(f.weapons), ...Object.keys(f.wHits)]) if (!WKINDS.includes(k)) out.push(`${id}: unknown weapon ${k}`);
        if (!f.name || !f.key || !f.vendor || !['defensive', 'aggressive', 'bench'].includes(f.style)) out.push(`${id}: side ${i} identity ${JSON.stringify([f.name, f.key, f.vendor, f.style])}`);
      });
      if ((m.mode === 'bench') !== (m.f[0].style === 'bench')) out.push(`${id}: mode ${m.mode} but style ${m.f[0].style}`);
    }
    return { n: M.length, out };
  });
  if (r.n !== want) throw new Error(`history has ${r.n} entries, expected ${want}`);
  if (r.out.length) throw new Error(`history entries look wrong:\n  ${r.out.join('\n  ')}`);
  console.log(`history OK: ${r.n} entries`);
}

async function checkHistoryCapAndClear(page) {
  const n0 = await histCount(page);
  await page.evaluate(() => { const M = histLoad(), a = []; for (let i = 0; i < 205; i++) a.push({ ...M[i % M.length], id: 'fake' + i }); localStorage.setItem(HKEY, JSON.stringify({ v: HVER, m: a })); });
  await page.evaluate(() => { openSel(); selEl.classList.remove('on'); goHome('intro'); });
  await runMatch(page, 'match with a full history');
  const capped = await page.evaluate(() => { const M = histLoad(); return [M.length, M[0].id.startsWith('fake')]; });
  if (capped[0] !== 200 || capped[1]) throw new Error(`history cap failed: ${capped[0]} entries, newest is fake: ${capped[1]}`);
  console.log(`history capped at 200 (had ${n0} real + 205 injected)`);
  await page.evaluate(() => cfgOpen());
  await page.click('#histBtn');
  await page.click('#histClear');
  if (await histCount(page) !== 200) throw new Error('clear history deleted without confirmation');
  await page.click('#histYes');
  const after = await page.evaluate(() => [histLoad().length, !!document.querySelector('#histBody .empty')]);
  if (after[0] !== 0 || !after[1]) throw new Error(`clear history left ${after[0]} entries, empty state shown: ${after[1]}`);
  await page.evaluate(() => cfgClose());
  assertClean('history cap and clear');
  console.log('history clear asks first, then empties and shows the empty state');
}

async function checkHistoryRobustness(page) {
  const play = async label => { await page.evaluate(() => { openSel(); selEl.classList.remove('on'); goHome('intro'); }); await runMatch(page, label); };
  for (const [label, raw] of [['corrupt JSON', '{"v":1,"m":[oops'], ['newer version', JSON.stringify({ v: 99, m: [{ id: 'future' }] })]]) {
    await page.evaluate(r => localStorage.setItem(HKEY, r), raw);
    await play(`match over ${label} history`);
    const kept = await page.evaluate(() => localStorage.getItem(HKEY));
    if (kept !== raw) throw new Error(`${label} history was overwritten: ${String(kept).slice(0, 80)}`);
    const ui = await page.evaluate(() => { cfgOpen(); histOpen(); const r = [!!$('histBody').querySelector('.empty'), !!$('histClear')]; cfgClose(); return r; });
    if (!ui[0] || !ui[1]) throw new Error(`${label} history: empty state ${ui[0]}, clear button ${ui[1]}`);
    console.log(`${label} history kept untouched by the next match`);
  }
  await page.evaluate(() => localStorage.removeItem(HKEY));
  await play('match to seed history');
  await page.evaluate(() => { const M = histLoad(); M.push({ ...M[0], id: 'broken', f: [{ name: 'x' }, M[0].f[1]] }); localStorage.setItem(HKEY, JSON.stringify({ v: HVER, m: M })); cfgOpen(); histOpen(); });
  await page.evaluate(() => { openSel(); selEl.classList.remove('on'); goHome('intro'); cfgOpen(); histOpen(); });
  await runMatch(page, 'match with a malformed entry and history open');
  const r = await page.evaluate(() => [histLoad().map(m => m.id).includes('broken'), histLoad().length, document.querySelectorAll('#histBody .hm').length]);
  if (r[0] || r[1] !== 2 || r[2] !== 2) throw new Error(`malformed entry handling: shown ${r[0]}, valid ${r[1]}, rows ${r[2]}`);
  await page.evaluate(() => cfgClose());
  assertClean('history robustness');
  console.log('malformed entries are skipped and do not break the match end');
}

async function checkRtlChevrons(page) {
  const r = await page.evaluate(() => { cfgOpen(); histOpen(); const v = [getComputedStyle($('histBack')).transform, getComputedStyle(document.querySelector('#histBtn .chev')).transform]; cfgClose(); return v; });
  if (r.some(v => v !== 'none')) throw new Error(`history chevrons are transformed in RTL (${r.join(', ')}); bidi mirroring already flips them`);
}

async function checkHome(page) {
  const h0 = await histCount(page);
  await page.evaluate(() => { window.__ab = []; addEventListener('matchabandoned', e => window.__ab.push(e.detail)); });
  await page.keyboard.press('h');
  const over = await page.evaluate(() => { const p = PAUSED; ff(60 * 4); return { p, phase, ab: matchAbandoned, sel: selEl.classList.contains('on') }; });
  if (over.p || over.phase !== 'select' || !over.sel || over.ab !== 0) throw new Error(`Home on the match-over screen should go straight to select: ${JSON.stringify(over)}`);
  await page.keyboard.press('Escape');
  if (await page.evaluate(() => PAUSED || phase !== 'select')) throw new Error('Esc on the select screen should do nothing');

  await pauseCase(page, 'pause mid-fight at 1x', { speed: 1, until: 'proj', open: 'click', resume: 'click' });
  await pauseCase(page, 'pause mid-fight at 8x', { speed: 8, until: 'fight', open: 'h', resume: 'Escape' });
  await pauseCase(page, 'pause during KO slow motion', { speed: 1, until: 'ko', open: 'Escape', resume: 'click' });

  await page.click('#go');
  await advance(page, 'fight');
  await page.click('#home');
  await page.click('#pRst');
  const rs = await page.evaluate(() => { let n = 0; while (phase !== 'intro' && n++ < 600) ff(1); return { phase, PAUSED, wins: [...wins], projs: projs.length, items: items.every(i => i.st === 'dock'), ab: matchAbandoned }; });
  if (rs.phase !== 'intro' || rs.PAUSED || rs.wins.join() !== '0,0' || rs.projs || !rs.items || rs.ab !== 4) throw new Error(`Restart match did not reset cleanly: ${JSON.stringify(rs)}`);
  await runMatch(page, 'match after Restart match');
  await page.evaluate(() => { setSpeed(1); goHome('select'); ff(60 * 4); });
  const ab = await page.evaluate(() => window.__ab.map(d => d.phase).join(','));
  if (ab !== 'fight,fight,ko,fight') throw new Error(`matchabandoned events were ${ab}`);
  const h1 = await histCount(page);
  if (h1 !== h0 + 1) throw new Error(`history went from ${h0} to ${h1} entries; only the one finished match should be recorded, not the 4 abandoned ones`);
  assertClean('home button');
  console.log('home button: pause freezes 1x, 8x and KO slow motion; resume, restart and quit are clean');
}

async function checkPausedRender(page) {
  await page.click('#go');
  await advance(page, 'fight');
  await page.evaluate(() => { render = window.__render; ff(1); shake = 12; });
  await page.click('#home');
  const r = await page.evaluate(() => {
    const g = cv.getContext('2d'), grab = () => g.getImageData(0, 0, cv.width, cv.height).data;
    ff(1); const a = grab(); ff(1); const b = grab();
    let same = a.length === b.length;
    for (let i = 0; same && i < a.length; i += 4) if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2]) same = false;
    const h = homeRect(), px = g.getImageData(Math.round((h.x + h.s * 0.12) * DPR), Math.round((h.y + h.s * 0.5) * DPR), 1, 1).data;
    return { same, px: [...px].slice(0, 3), shake };
  });
  await page.click('#pQuit');
  await page.evaluate(() => { render = () => {}; let n = 0; while (phase !== 'select' && n++ < 600) ff(1); });
  if (!r.same) throw new Error('paused frames differ (screen shake or other motion while paused)');
  const [R, G, B] = r.px;
  if (!(R > 180 && G > 80 && G < 200 && B < 90)) throw new Error(`Home icon not drawn where expected, pixel rgb(${r.px})`);
  assertClean('paused rendering');
  console.log('paused rendering: frame is still, Home icon drawn');
}

async function checkCamera(page) {
  for (const [w, h] of [[800, 600], [1000, 700], [1440, 900]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForFunction(([w, h]) => VW === w && VH === h, [w, h]);
    const r = await page.evaluate(() => {
      const keep = { phase, phaseT, koL, xs: F.map(f => f.x), cam: { ...cam } }, out = [];
      const sx = x => (x - cam.x) * cam.z + W / 2;
      for (const ph of ['fight', 'ko']) {
        phase = ph; phaseT = 0.5; koL = F[1]; F[0].x = W - 110; F[1].x = W - 40;
        for (let i = 0; i < 400; i++) camUpd(1 / 60);
        const hm = homeRect(), folder = sx(slotX(0));
        if (sx(F[1].x) > W - 10) out.push(`${ph}: fighter at the right wall drawn at x=${Math.round(sx(F[1].x))}`);
        if (hm.x + hm.s > folder) out.push(`${ph}: Home icon (${Math.round(hm.x)}..${Math.round(hm.x + hm.s)}) overlaps the folder at ${Math.round(folder)}`);
        if (sx(dockX() + GAP) < 0) out.push(`${ph}: Home cell scrolled off screen`);
      }
      Object.assign(cam, keep.cam); phase = keep.phase; phaseT = keep.phaseT; koL = keep.koL; F.forEach((f, i) => f.x = keep.xs[i]);
      return out;
    });
    if (r.length) throw new Error(`camera at ${w}px: ${r.join('; ')}`);
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.waitForFunction(() => VW === 1280);
  console.log('camera keeps the right wall and the Home cell on screen at 800, 1000 and 1440px');
}

async function advance(page, until) {
  const ok = await page.evaluate(until => {
    for (let n = 0; n < 60 * 300; n++) {
      ff(1);
      if (until === 'ko' && phase === 'ko' && timeScale < 1) return true;
      if (until === 'fight' && phase === 'fight' && phaseT > 2 && (projs.length || items.some(i => i.st !== 'dock'))) return true;
      if (until === 'proj' && phase === 'fight' && projs.length) return true;
    }
    return false;
  }, until);
  if (!ok) throw new Error(`never reached ${until}`);
}

async function pauseCase(page, label, { speed, until, open, resume }) {
  await page.click('#go');
  await advance(page, until);
  await page.evaluate(s => setSpeed(s), speed);
  if (open === 'click') await page.click('#home'); else await page.keyboard.press(open);
  const snap = () => JSON.stringify([phase, phaseT, timeScale, msgT, F.map(f => [f.x, f.y, f.hp, f.st, f.meter, f.T]), projs.map(p => [p.x, p.y]), items.map(i => [i.st, i.x, i.y])]);
  const fr = await page.evaluate(snap => {
    const s = new Function(`return (${snap})()`);
    const before = s(), out = { paused: PAUSED, shown: !pauseEl.hidden, focus: document.activeElement.id, cfg: cfg.hidden, projs: projs.length };
    ff(120);
    for (let i = 0; i < 10; i++) loop(last + 1000 / 60);
    out.frozen = s() === before;
    return out;
  }, snap.toString());
  if (!fr.paused || !fr.shown || fr.focus !== 'pRes' || !fr.cfg) throw new Error(`${label}: dialog did not open properly ${JSON.stringify(fr)}`);
  if (!fr.frozen) throw new Error(`${label}: simulation advanced while paused`);
  if (until === 'proj' && !fr.projs) throw new Error(`${label}: no projectile in flight when paused`);
  if (resume === 'click') await page.click('#pRes'); else await page.keyboard.press(resume);
  const rs = await page.evaluate(sp => {
    const out = { paused: PAUSED, shown: !pauseEl.hidden, focus: document.activeElement.id };
    const p0 = phase, t0 = phaseT;
    loop(last + 1000 / 60);
    out.step = phase === p0 ? (phaseT - t0) / (1 / 60) : sp;
    return out;
  }, speed);
  if (rs.paused || rs.shown || rs.focus !== 'home') throw new Error(`${label}: resume failed ${JSON.stringify(rs)}`);
  if (Math.abs(rs.step - speed) > 0.01) throw new Error(`${label}: one frame after resume advanced ${rs.step.toFixed(2)} ticks, expected ${speed}`);
  await page.keyboard.press('h');
  await page.click('#pQuit');
  const q = await page.evaluate(() => {
    const out = { paused: PAUSED, ts: timeScale, ab: matchAbandoned };
    let n = 0;
    while (phase !== 'select' && n++ < 60 * 6) ff(1);
    return Object.assign(out, { phase, sel: selEl.classList.contains('on'), shown: !pauseEl.hidden, home: homeBtn.hidden, projs: projs.length,
      items: items.filter(i => i.st !== 'dock').map(i => `${i.kind}:${i.st}`), fighters: F.filter(f => f.st !== 'docked' || f.item).map(f => f.st) });
  });
  if (q.paused || q.ts !== 1 || q.phase !== 'select' || !q.sel || q.shown || !q.home || q.projs || q.items.length || q.fighters.length)
    throw new Error(`${label}: quit left a bad state ${JSON.stringify(q)}`);
  await page.evaluate(() => setSpeed(1));
  assertClean(label);
  console.log(`${label}: frozen while paused, resumed at ${speed}x, quit to select cleanly`);
}

function assertClean(stage) {
  if (problems.length) throw new Error(`${stage}: ${problems.join('; ')}`);
}

async function runMatch(page, label) {
  const r = await page.evaluate(({ STUCK_LIMIT, MATCH_LIMIT }) => {
    const idle = new Set(['fight', 'match', 'select']);
    const seen = [];
    let t = 0, since = 0, last = phase;
    seen.push(last);
    while (t < MATCH_LIMIT * 60) {
      ff(1);
      t++;
      if (phase !== last) { last = phase; since = t; seen.push(phase); }
      if (!idle.has(phase) && (t - since) / 60 > STUCK_LIMIT) return { ok: false, why: `stuck in "${phase}" for over ${STUCK_LIMIT}s`, seen, t };
      if (phase === 'match') { ff(90); return { ok: true, seen, t, wins: [...wins], end: getComputedStyle(document.getElementById('end')).display }; }
    }
    return { ok: false, why: `no result after ${MATCH_LIMIT}s`, seen, t };
  }, { STUCK_LIMIT, MATCH_LIMIT });
  const path = r.seen.join(' > ');
  if (!r.ok) throw new Error(`${label}: ${r.why} (${(r.t / 60).toFixed(1)}s simulated; ${path})`);
  if (Math.max(...r.wins) !== 2) throw new Error(`${label}: reached match with wins ${r.wins}`);
  if (r.end !== 'flex') throw new Error(`${label}: end buttons not shown`);
  if (!r.seen.includes('fight')) throw new Error(`${label}: never reached fight (${path})`);
  assertClean(label);
  console.log(`${label}: ${r.wins.join('-')} in ${(r.t / 60).toFixed(1)}s simulated`);
}

async function checkLanguages(page) {
  const langs = await page.evaluate(() => LANGS.map(l => l[0]));
  await page.evaluate(() => { cfgOpen($('gear')); });
  const bad = [];
  for (const code of langs) {
    await page.selectOption('#lng', code);
    await page.waitForFunction(c => LANG === c, code, { timeout: 10000 });
    const r = await page.evaluate(code => {
      const en = STR.en, tr = STR[code], out = [];
      const ph = s => ((Array.isArray(s) ? s.join('|') : s).match(/\{\w+\}/g) || []).sort().join();
      for (const k in en) {
        if (!(k in tr)) { out.push(`missing key ${k}`); continue; }
        const a = Array.isArray(en[k]), b = Array.isArray(tr[k]);
        if (a !== b || (b ? !tr[k].length || tr[k].some(x => typeof x !== 'string' || !x.trim()) : typeof tr[k] !== 'string' || !tr[k].trim())) out.push(`wrong shape for ${k}`);
        else if (ph(en[k]) !== ph(tr[k])) out.push(`placeholders differ in ${k}: ${ph(tr[k])} vs ${ph(en[k])}`);
      }
      for (const k in tr) if (!(k in en)) out.push(`unknown key ${k}`);
      const de = document.documentElement, rtl = ['ar', 'fa', 'he', 'ur'].includes(code.split('-')[0]);
      if (de.lang !== code) out.push(`html lang is ${de.lang}`);
      if (de.dir !== (rtl ? 'rtl' : 'ltr')) out.push(`html dir is ${de.dir}`);
      const g = document.createElement('canvas').getContext('2d'), wide = [];
      const fit = (k, size, max, font = `900 ${size}px ${FF}`) => { g.font = font; for (const s of [].concat(t(k))) { const w = g.measureText(s).width; if (w > max) wide.push(`${k} "${s}" is ${Math.round(w)}px (max ${max})`); } };
      const shrink = (k, size) => { for (const s of [].concat(t(k))) { const k2 = popSize(s, size, POP_MAX) / size; if (k2 < 0.75) wide.push(`${k} "${s}" would shrink to ${Math.round(k2 * 100)}% to fit ${POP_MAX}px`); } };
      for (const k of Object.keys(en)) {
        if (k.startsWith('sp.')) shrink(k, 22);
        else if (k.startsWith('item.')) shrink(k, 26);
      }
      shrink('counter', 22); shrink('big_hits', 30); shrink('crack', 18);
      fit('tokens', 13, 120, `700 13px ui-monospace,Menlo,monospace,${FF}`);
      g.font = `600 14px ${FF}`;
      for (const k of Object.keys(en).filter(k => k.startsWith('lines.') || k.startsWith('intro')))
        for (const s of [].concat(t(k))) { const n = wrapText(g, s, 300).length; if (n > 3) wide.push(`${k} "${s}" wraps to ${n} lines`); }
      return { out: out.concat(wide) };
    }, code);
    if (r.out.length) bad.push(`${code}:\n    ${r.out.join('\n    ')}`);
  }
  if (bad.length) throw new Error(`language table problems:\n  ${bad.join('\n  ')}`);
  console.log(`string tables OK for ${langs.length} languages`);

  await page.evaluate(() => cfgClose());
  for (const code of langs) {
    await page.evaluate(c => setLang(c, false), code);
    await page.waitForFunction(c => LANG === c, code);
    await page.evaluate(() => { openSel(); renderFoot(); selEl.classList.remove('on'); goHome('intro'); });
    await runMatch(page, `match in ${code}`);
    if (['ar', 'fa', 'he', 'ur'].includes(code.split('-')[0])) await checkRtlChevrons(page);
    await page.evaluate(() => {
      cfgOpen(); histOpen();
      $('histBody').querySelector('.hm').click();
      $('tabS').click(); $('tabR').click();
      $('histClear').click(); $('histBody').parentElement.querySelector('#histActs button:last-child').click();
      cfgClose();
    });
  }
  const miss = await page.evaluate(() => [...window.__i18nMiss]);
  if (miss.length) throw new Error(`strings fell back to English: ${miss.join(', ')}`);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.waitForFunction(() => VW === 375 && VH === 812);
  const over = [];
  for (const code of langs) {
    await page.evaluate(c => setLang(c, false), code);
    await page.waitForFunction(c => LANG === c, code);
    const o = await page.evaluate(() => {
      openSel(); cfgOpen($('selGear'));
      const out = [];
      const sel = ['#sel .wrap', '.modes', '.modes button', '#go', '#sel .sub', '.pk .lbl', '#cfg', '#cfg .ln', '#cfg .hd', '#cfg .themes button', '#cfg .hint', '#spd', '#foot'];
      for (const q of sel) document.querySelectorAll(q).forEach(e => { if (e.scrollWidth > e.clientWidth + 1) out.push(`${q} "${e.textContent.trim().slice(0, 40)}" ${e.scrollWidth}>${e.clientWidth}`); });
      const aa = document.querySelector('#foot a[href="https://artificialanalysis.ai/"]');
      if (!aa || !aa.offsetParent || aa.textContent !== 'Artificial Analysis') out.push('footer has no visible Artificial Analysis credit');
      const r = $('cfg').getBoundingClientRect();
      if (r.left < 0 || r.right > innerWidth) out.push(`settings panel off screen ${Math.round(r.left)}..${Math.round(r.right)}`);
      const hsel = ['#cfg', '#hist .hd', '#hist .tabs button', '#hist .local', '#hist .acts button', '#hist .acts p', '.hm', '.hm small', '.vsx', '.vf', '.stt .lb', '.stt .v', '.rl', '.bdg span', '.kpi div', '.sec', '.fact', '.h2h', '.wr', '.wr small', '#hist .bk2'];
      const chk = view => { for (const q of hsel) document.querySelectorAll(q).forEach(e => { if (e.offsetParent && e.scrollWidth > e.clientWidth + 1) out.push(`${view} ${q} "${e.textContent.trim().slice(0, 40)}" ${e.scrollWidth}>${e.clientWidth}`); }); const b = $('cfg').getBoundingClientRect(); if (b.left < 0 || b.right > innerWidth) out.push(`${view}: panel off screen`); };
      histOpen(); chk('history list');
      $('histBody').querySelector('.hm').click(); chk('history detail');
      $('tabS').click(); chk('history stats');
      $('tabR').click(); $('histClear').click(); chk('clear confirm');
      cfgClose(); selEl.classList.remove('on');
      camUpd(9); placeHome(); homeBtn.classList.add('tipOn'); pauseEl.hidden = false;
      for (const q of ['#pause .box', '#pause h2', '#pause button', '#pause .hint']) document.querySelectorAll(q).forEach(e => { if (e.scrollWidth > e.clientWidth + 1) out.push(`${q} "${e.textContent.trim().slice(0, 40)}" ${e.scrollWidth}>${e.clientWidth}`); });
      const hb = homeBtn.getBoundingClientRect(), tip = homeBtn.querySelector('.tip').getBoundingClientRect();
      if (hb.width < 44 || hb.height < 44) out.push(`home button is ${Math.round(hb.width)}x${Math.round(hb.height)}, under 44px`);
      if (hb.left < 0 || hb.right > innerWidth || hb.bottom > innerHeight) out.push(`home button off screen ${Math.round(hb.left)}..${Math.round(hb.right)}`);
      if (tip.left < 0 || tip.right > innerWidth) out.push(`home tooltip off screen ${Math.round(tip.left)}..${Math.round(tip.right)}`);
      pauseEl.hidden = true; homeBtn.classList.remove('tipOn');
      return out;
    });
    if (o.length) over.push(`${code}: ${o.join('; ')}`);
  }
  if (over.length) throw new Error(`text overflows at 375px:\n  ${over.join('\n  ')}`);
  assertClean('language cycle');
  console.log(`cycled ${langs.length} languages: matches ran, no fallbacks, no overflow at 375px`);
}

async function checkAnalytics() {
  const ctx = await browser.newContext();
  try {
    const page = await ctx.newPage();
    page.on('pageerror', e => problems.push(`page error on live host: ${e.message}`));
    const beacons = [];
    await page.route('https://static.cloudflareinsights.com/**', r => { beacons.push(r.request().url()); r.fulfill({ status: 200, contentType: 'text/javascript', body: '' }); });
    await page.route('https://dock-brawl.obadasemary.workers.dev/**', async r => {
      const u = new URL(r.request().url());
      r.fulfill({ response: await r.fetch({ url: new URL(u.pathname + u.search, url).href }) });
    });
    await page.goto('https://dock-brawl.obadasemary.workers.dev/', { waitUntil: 'load' });
    await page.waitForFunction(() => phase === 'select', null, { timeout: 15000 });
    const cfg = await page.evaluate(() => [...document.querySelectorAll('script[data-cf-beacon]')].map(s => [s.src, s.getAttribute('data-cf-beacon')]));
    if (cfg.length !== 1) throw new Error(`expected one analytics beacon on the live host, found ${cfg.length}`);
    const [src, attr] = cfg[0];
    if (src !== 'https://static.cloudflareinsights.com/beacon.min.js') throw new Error(`analytics beacon src is ${src}`);
    let token;
    try { token = JSON.parse(attr).token; } catch { throw new Error(`data-cf-beacon is not JSON: ${attr}`); }
    if (token !== '4db830d32d86455096c9feb2bd59da61') throw new Error(`analytics token is ${token}`);
    if (beacons.length !== 1) throw new Error(`expected one beacon request, saw ${beacons.length}`);
    assertClean('analytics on the live host');
    console.log('analytics beacon loads once with the right token on the live host only');
  } finally {
    await ctx.close();
  }
}

async function checkMobileHome(page, name) {
  const ph = await page.evaluate(() => { ff(1); return inMatch() ? phase : null; });
  if (!ph) throw new Error(`${name}: not in a match when checking Home (${await page.evaluate(() => phase)})`);
  const geo = () => page.evaluate(() => {
    const inV = b => b.left >= 0 && b.top >= 0 && b.right <= innerWidth && b.bottom <= innerHeight;
    const r = q => { const b = document.querySelector(q).getBoundingClientRect(); return { q, ok: inV(b), w: b.width, h: b.height, b: [b.left, b.top, b.right, b.bottom].map(Math.round).join(',') }; };
    return [r('#home'), ...(pauseEl.hidden ? [] : [r('#pause .box'), ...[...document.querySelectorAll('#pause button')].map(e => r('#' + e.id))])];
  });
  const bad = [];
  for (const g of await geo()) if (!g.ok || Math.min(g.w, g.h) < 44) bad.push(`${g.q} at ${g.b} (${Math.round(g.w)}x${Math.round(g.h)})`);
  await page.tap('#home');
  if (!(await page.evaluate(() => PAUSED))) bad.push('tapping Home did not pause');
  for (const g of await geo()) if (!g.ok || (g.q !== '#pause .box' && g.h < 44)) bad.push(`${g.q} at ${g.b} (${Math.round(g.w)}x${Math.round(g.h)})`);
  await page.tap('#pRes');
  if (await page.evaluate(() => PAUSED)) bad.push('tapping Resume did not resume');
  if (bad.length) throw new Error(`${name} Home/pause: ${bad.join('; ')}`);
}

async function checkMobile(browser) {
  const views = [['portrait', 390, 844], ['landscape', 844, 390]];
  for (const [name, w, h] of views) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
    const page = await ctx.newPage();
    page.on('console', m => { if (m.type() === 'error') problems.push(`${name} console error: ${m.text()}`); });
    page.on('pageerror', e => problems.push(`${name} page error: ${e.message}`));
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => phase === 'select' && ENTRIES.length > 0, null, { timeout: 15000 });
    const selOver = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (selOver > 0) throw new Error(`${name}: select screen scrolls sideways by ${selOver}px`);
    await page.evaluate(() => { window.requestAnimationFrame = () => 0; render = () => {}; });
    await page.click('#go');
    const flip = name === 'portrait' ? [844, 390] : [390, 844];
    const r = await page.evaluate(MATCH_LIMIT => {
      const out = [], seen = new Set();
      const proj = (x, y) => [((x - cam.x) * cam.z + W / 2) * SCALE, ((y - H) * cam.z + H) * SCALE];
      const body = f => { const k = cam.z * SCALE, bs = []; for (const [n, p] of Object.entries(f.sk)) { if (!Array.isArray(p) || p.length !== 2) continue; const [x, y] = proj(p[0], p[1]), r = (n === 'head' ? R : 4) * k; bs.push([x - r, y - r, x + r, y + r]); } return { left: Math.min(...bs.map(b => b[0])), top: Math.min(...bs.map(b => b[1])), right: Math.max(...bs.map(b => b[2])), bottom: Math.max(...bs.map(b => b[3])) }; };
      const inV = (b, pad = 0) => b.left >= -pad && b.top >= -pad && b.right <= innerWidth + pad && b.bottom <= innerHeight + pad;
      const fmt = b => [b.left, b.top, b.right, b.bottom].map(Math.round).join(',');
      const note = (k, m) => { if (!seen.has(k)) { seen.add(k); out.push(m); } };
      let samples = 0;
      const check = () => {
        samples++;
        const de = document.documentElement;
        if (de.scrollWidth > de.clientWidth) note('scroll', `page scrolls sideways: ${de.scrollWidth}>${de.clientWidth}`);
        for (const q of ['#s0', '#s1', '#spd']) { const b = document.querySelector(q).getBoundingClientRect(); if (!inV(b)) note(q, `${q} outside viewport at ${fmt(b)}`); }
        const [dl] = proj(dockX(), 0), [dr] = proj(dockX() + dockW(), 0), [, dt] = proj(0, dockY());
        if (dl < 0 || dr > innerWidth || dt > innerHeight - 10) note('dock', `dock outside viewport: x ${Math.round(dl)}..${Math.round(dr)}, top ${Math.round(dt)}`);
        for (const f of F) {
          if (!f.sk) continue;
          const b = body(f);
          if (!inV(b, 2)) note('f' + f.i + phase, `fighter ${f.i} off screen in ${phase} (${f.st}${f.mvName ? ' ' + f.mvName : ''}) at ${fmt(b)} in ${Math.round(innerWidth)}x${Math.round(innerHeight)}`);
        }
      };
      let t = 0;
      while (t < MATCH_LIMIT * 60 && phase !== 'match') { ff(1); t++; if (['fight', 'ko', 'roundEnd'].includes(phase) && t % 20 === 0) check(); if (t === 60 * 25) break; }
      return { out, samples, t, phase };
    }, MATCH_LIMIT);
    if (!r.samples) throw new Error(`${name}: never sampled a fight (${r.phase})`);
    await checkMobileHome(page, name);
    await page.setViewportSize({ width: flip[0], height: flip[1] });
    await page.waitForFunction(([fw, fh]) => Math.round(W * SCALE) === fw && Math.round(H * SCALE) === fh, flip, { timeout: 5000 });
    await checkMobileHome(page, `${name} rotated`);
    const r2 = await page.evaluate(MATCH_LIMIT => {
      const out = [], seen = new Set();
      const proj = (x, y) => [((x - cam.x) * cam.z + W / 2) * SCALE, ((y - H) * cam.z + H) * SCALE];
      const body = f => { const k = cam.z * SCALE, bs = []; for (const [n, p] of Object.entries(f.sk)) { if (!Array.isArray(p) || p.length !== 2) continue; const [x, y] = proj(p[0], p[1]), r = (n === 'head' ? R : 4) * k; bs.push([x - r, y - r, x + r, y + r]); } return { left: Math.min(...bs.map(b => b[0])), top: Math.min(...bs.map(b => b[1])), right: Math.max(...bs.map(b => b[2])), bottom: Math.max(...bs.map(b => b[3])) }; };
      let samples = 0, t = 0;
      let endT = 0;
      while (t < MATCH_LIMIT * 60 && endT < 120) {
        ff(1); t++; if (phase === 'match') endT++;
        if (['fight', 'ko', 'roundEnd', 'match'].includes(phase) && t % 20 === 0) {
          samples++;
          if (document.documentElement.scrollWidth > document.documentElement.clientWidth) { if (!seen.has('s')) { seen.add('s'); out.push('page scrolls sideways after rotation'); } }
          for (const f of F) {
            if (!f.sk) continue;
            const b = body(f);
            if (b.left < -2 || b.right > innerWidth + 2 || b.top < -2 || b.bottom > innerHeight + 2) { const k = 'f' + f.i + phase; if (!seen.has(k)) { seen.add(k); out.push(`after rotation fighter ${f.i} off screen in ${phase} (${f.st}${f.mvName ? ' ' + f.mvName : ''}) at ${[b.left, b.top, b.right, b.bottom].map(Math.round).join(',')} in ${innerWidth}x${innerHeight} x=${Math.round(f.x)} W=${Math.round(W)} cam=${Math.round(cam.x)}/${cam.z.toFixed(2)} t=${t}`); } }
          }
        }
      }
      return { out, samples, t, phase, wins: [...wins] };
    }, MATCH_LIMIT);
    await ctx.close();
    const all = r.out.concat(r2.out);
    if (r2.phase !== 'match' || Math.max(...r2.wins) !== 2) all.push(`match did not finish after rotation (${r2.phase}, wins ${r2.wins})`);
    if (all.length) throw new Error(`${name} ${w}x${h} layout problems:\n  ${all.join('\n  ')}`);
    assertClean(`mobile ${name}`);
    console.log(`mobile ${name} ${w}x${h}: ${r.samples + r2.samples} fight samples on screen, rotated to ${flip.join('x')} mid-match, finished ${r2.wins.join('-')}`);
  }
}
