import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const PUBLIC = process.env.PUBLIC_DIR || fileURLToPath(new URL('../public/', import.meta.url));
const TYPES = { '.html': 'text/html', '.json': 'application/json', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png' };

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

const SELECT = 'cfgClose();setPhase("select");openSel();';
const PANEL = `${SELECT}cfgOpen();`;
const ARENA = 'cfgClose();selEl.classList.remove("on");setPhase("match");endEl.style.display="flex";';
const FIGHT = 'cfgClose();pauseClose(false);selEl.classList.remove("on");endEl.style.display="none";setPhase("fight");placeHome();';
const PAUSE = `${FIGHT}pauseOpen();`;

const CONTROLS = [
  { name: 'select gear', sel: '#selGear', reset: SELECT, ok: '!cfg.hidden' },
  { name: 'fair mode', sel: '.modes button[data-m="fair"]', reset: `${SELECT}MODE="bench";openSel();`, ok: 'MODE==="fair"' },
  { name: 'benchmark mode', sel: '.modes button[data-m="bench"]', reset: `${SELECT}MODE="fair";openSel();`, ok: 'MODE==="bench"' },
  { name: 'player 1 slot', sel: '#pk0', reset: `${SELECT}selSlot=1;openSel();`, ok: 'selSlot===0' },
  { name: 'player 2 slot', sel: '#pk1', reset: `${SELECT}selSlot=0;openSel();`, ok: 'selSlot===1' },
  { name: 'effort button', sel: '#grid .card .eff button:not([disabled])', reset: `${SELECT}window.__pick=PICK[0];selSlot=0;PICK[0]=null;openSel();`, ok: 'PICK[0]!==null', after: 'if(!PICK[0])PICK[0]=window.__pick;' },
  { name: 'fight', sel: '#go', reset: SELECT, ok: 'phase==="intro"' },
  { name: 'close settings', sel: '#cfgX', reset: PANEL, ok: 'cfg.hidden' },
  { name: 'sound switch', sel: '#sndSw', reset: `${PANEL}setSound(true);`, ok: '!SND.on', after: 'setSound(true);' },
  { name: 'volume', sel: '#vol', reset: PANEL, probeOnly: true },
  { name: 'language', sel: '#lng', reset: PANEL, probeOnly: true },
  { name: 'dark theme', sel: '#themes button[data-t="dark"]', reset: `${PANEL}setTheme("default");`, ok: 'document.querySelector(\'#themes button[data-t="dark"]\').getAttribute("aria-checked")==="true"', after: 'setTheme("default");' },
  { name: 'default theme', sel: '#themes button[data-t="default"]', reset: `${PANEL}setTheme("dark");`, ok: 'document.querySelector(\'#themes button[data-t="default"]\').getAttribute("aria-checked")==="true"' },
  ...[1, 2, 4, 8].map(s => ({ name: `speed ${s}x`, sel: `#spd button[data-s="${s}"]`, reset: `${ARENA}setSpeed(${s === 1 ? 2 : 1});`, ok: `speed===${s}`, after: 'setSpeed(1);' })),
  { name: 'arena gear', sel: '#gear', reset: ARENA, ok: '!cfg.hidden' },
  { name: 'rematch', sel: '#btn', reset: ARENA, ok: 'phase==="returning"&&afterReturn==="intro"' },
  { name: 'change fighters', sel: '#btn2', reset: ARENA, ok: 'phase==="returning"&&afterReturn==="select"' },
  { name: 'home (pause)', sel: '#home', reset: FIGHT, ok: 'PAUSED&&!pauseEl.hidden', after: 'pauseClose(false);' },
  { name: 'home (match over)', sel: '#home', reset: `${ARENA}placeHome();`, ok: 'phase==="returning"&&afterReturn==="select"' },
  { name: 'resume', sel: '#pRes', reset: PAUSE, ok: '!PAUSED' },
  { name: 'restart match', sel: '#pRst', reset: PAUSE, ok: '!PAUSED&&phase==="returning"&&afterReturn==="intro"' },
  { name: 'quit to home', sel: '#pQuit', reset: PAUSE, ok: '!PAUSED&&phase==="returning"&&afterReturn==="select"' },
];

const CONTEXTS = [
  { name: 'desktop', lang: 'en', opts: { viewport: { width: 1280, height: 800 } }, min: 32 },
  { name: 'desktop', lang: 'ar', opts: { viewport: { width: 1280, height: 800 } }, min: 32 },
  { name: 'phone', lang: 'en', opts: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 3 }, min: 44 },
  { name: 'phone', lang: 'ar', opts: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 3 }, min: 44 },
];

async function points(page, sel) {
  return page.evaluate(sel => {
    const el = document.querySelector(sel);
    if (!el) return null;
    el.scrollIntoView({ block: 'center', inline: 'center' });
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    const rad = Math.max(...['borderTopLeftRadius', 'borderTopRightRadius', 'borderBottomLeftRadius', 'borderBottomRightRadius'].map(k => parseFloat(cs[k]) || 0));
    const d = Math.min(Math.max(3, Math.ceil(0.3 * Math.min(rad, r.width / 2, r.height / 2)) + 1), r.width / 2 - 1, r.height / 2 - 1);
    const pts = [['centre', r.left + r.width / 2, r.top + r.height / 2], ['top-left', r.left + d, r.top + d], ['top-right', r.right - d, r.top + d], ['bottom-left', r.left + d, r.bottom - d], ['bottom-right', r.right - d, r.bottom - d]];
    const owner = (x, y) => { const h = document.elementFromPoint(x, y); return h && (h === el || el.contains(h)) ? null : h ? h.id ? `#${h.id}` : `${h.tagName.toLowerCase()}.${h.className}` : 'nothing'; };
    return { w: r.width, h: r.height, pts: pts.map(([n, x, y]) => ({ n, x, y, cover: owner(x, y) })) };
  }, sel);
}

async function runContext(browser, c) {
  const label = `${c.name}/${c.lang}`;
  const fails = [];
  const ctx = await browser.newContext(c.opts);
  const page = await ctx.newPage();
  page.on('pageerror', e => fails.push(`${label}: page error ${e.message}`));
  await page.addInitScript(l => { try { localStorage.setItem('dbLang', l); } catch (e) {} }, c.lang);
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForFunction(() => phase === 'select' && ENTRIES.length > 0, null, { timeout: 15000 });
  const dir = await page.evaluate(() => { window.requestAnimationFrame = () => 0; return document.documentElement.dir || 'ltr'; });
  if (c.lang === 'ar' && dir !== 'rtl') fails.push(`${label}: expected dir=rtl, got ${dir}`);
  let clicks = 0;
  for (const ctl of CONTROLS) {
    await page.evaluate(ctl.reset);
    const box = await points(page, ctl.sel);
    if (!box) { fails.push(`${label} ${ctl.name}: ${ctl.sel} not found`); continue; }
    if (Math.min(box.w, box.h) < c.min - 0.5 && ctl.sel !== '#sndSw' && ctl.sel !== '#vol') fails.push(`${label} ${ctl.name}: ${Math.round(box.w)}x${Math.round(box.h)} is under ${c.min}px`);
    for (const p of box.pts) {
      if (p.cover) { fails.push(`${label} ${ctl.name} ${p.n}: covered by ${p.cover}`); continue; }
      if (ctl.probeOnly) continue;
      await page.evaluate(ctl.reset);
      const again = await points(page, ctl.sel);
      const q = again.pts.find(x => x.n === p.n);
      if (c.opts.hasTouch) await page.touchscreen.tap(q.x, q.y);
      else await page.mouse.click(q.x, q.y);
      clicks++;
      const ok = await page.waitForFunction(ctl.ok, null, { timeout: 1000 }).then(() => true, () => false);
      if (!ok) fails.push(`${label} ${ctl.name} ${p.n}: click at ${Math.round(q.x)},${Math.round(q.y)} did not activate`);
      if (ctl.after) await page.evaluate(ctl.after);
    }
  }
  const pad = c.min === 44 ? 8 : 6;
  const swPad = await page.evaluate(pad => { cfgClose(); setPhase('select'); openSel(); cfgOpen(); const el = $('sndSw'), r = el.getBoundingClientRect(); return [[r.left + r.width / 2, r.top - pad + 1], [r.left + r.width / 2, r.bottom + pad - 1]].every(([x, y]) => document.elementFromPoint(x, y) === el); }, pad);
  if (!swPad) fails.push(`${label} sound switch: hit area does not reach ${pad}px above and below the pill`);
  await ctx.close();
  console.log(`${label}: ${CONTROLS.length} controls, ${clicks} clicks, ${fails.length ? 'FAIL' : 'ok'}`);
  return fails;
}

const browser = await chromium.launch();
let fails = [];
try {
  fails = (await Promise.all(CONTEXTS.map(c => runContext(browser, c)))).flat();
} finally {
  await browser.close();
  server.close();
}
if (fails.length) {
  console.error(`\n${fails.length} hit-area problem(s):\n  ${fails.join('\n  ')}`);
  process.exit(1);
}
console.log('hit areas OK');
