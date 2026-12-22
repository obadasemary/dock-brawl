import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const PUBLIC = fileURLToPath(new URL('../public/', import.meta.url));
const OUT = process.env.OG_OUT || fileURLToPath(new URL('../public/og.jpg', import.meta.url));
const SEED = Number(process.env.OG_SEED || 42);
if (!Number.isInteger(SEED) || SEED < 1 || SEED >= 2147483647) throw new Error('OG_SEED must be an integer from 1 to 2147483646');
const MOMENT = process.env.OG_MOMENT || 'clash';
const TYPES = { '.html': 'text/html', '.json': 'application/json', '.js': 'text/javascript', '.png': 'image/png' };
const [A, B] = (process.argv[2] || 'claude-opus-5-6@max,gpt-6-3-astra@max').split(',');

const server = createServer(async (req, res) => {
  const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
  const file = join(PUBLIC, path.endsWith('/') ? `${path}index.html` : path);
  try { res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream' }); res.end(await readFile(file)); }
  catch { res.writeHead(404); res.end(); }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1, colorScheme: 'dark' });
  await page.addInitScript(seed => { try { localStorage.setItem('dbLang', 'en'); localStorage.setItem('dbTheme', 'dark'); } catch (e) {} Math.random = (s => () => (s = (s * 16807) % 2147483647) / 2147483647)(seed); }, SEED);
  await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
  await page.waitForFunction(() => phase === 'select' && ENTRIES.length > 0);
  await page.evaluate(([a, b]) => {
    const find = k => ENTRIES.find(e => e.key === k);
    if (!find(a) || !find(b)) throw new Error(`unknown entry ${a} or ${b}`);
    PICK = [find(a), find(b)];
    document.getElementById('go').disabled = false;
    document.getElementById('go').click();
  }, [A, B]);
  const MOMENTS = {
    clash: () => phase === 'fight' && phaseT > 3 && F.every(f => f.hp > f.maxHp * 0.35) && Math.abs(F[0].x - F[1].x) < 260 && (projs.length || F.some(f => f.item)) && Math.abs((F[0].x + F[1].x) / 2 - W / 2) < 110,
    special: () => phase === 'fight' && phaseT > 2 && projs.length >= 3 && Math.abs(F[0].x - F[1].x) < 420 && Math.abs((F[0].x + F[1].x) / 2 - W / 2) < 110,
    air: () => phase === 'fight' && phaseT > 2 && F.some(f => f.y < GROUND() - 140) && Math.abs(F[0].x - F[1].x) < 300 && Math.abs((F[0].x + F[1].x) / 2 - W / 2) < 110,
    ko: () => phase === 'ko' && timeScale < 1 && phaseT > 0.25 && Math.abs((F[0].x + F[1].x) / 2 - W / 2) < 110,
  };
  if (!MOMENTS[MOMENT]) throw new Error(`OG_MOMENT must be one of ${Object.keys(MOMENTS).join(', ')}`);
  await page.waitForFunction(MOMENTS[MOMENT], null, { timeout: 120000, polling: 30 });
  await page.evaluate(() => {
    PAUSED = true;
    const spd = document.getElementById('spd'); if (spd) spd.style.visibility = 'hidden';
    const o = document.createElement('div');
    o.style.cssText = 'position:fixed;left:0;right:0;top:74px;text-align:center;font-family:var(--ff);color:#f2f1f7;pointer-events:none;z-index:99';
    o.innerHTML = '<div style="font-size:64px;font-weight:900;letter-spacing:4px;line-height:1;text-shadow:0 4px 24px rgba(0,0,0,.6)">DOCK BRAWL</div>'
      + '<div style="margin-top:8px;font-size:24px;font-weight:600;opacity:.85">AI models fight as stick figures, powered by real benchmarks</div>';
    document.body.appendChild(o);
  });
  await page.waitForTimeout(150);
  await page.screenshot({ path: OUT, type: 'jpeg', quality: 88 });
  console.log(`wrote ${OUT} (${A} vs ${B})`);
} finally {
  await browser.close();
  server.close();
}
