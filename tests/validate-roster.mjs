import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const root = new URL('../public/', import.meta.url);
const html = readFileSync(new URL('index.html', root), 'utf8');
const errors = [];
const fail = (where, msg) => errors.push(`${where}: ${msg}`);

let roster;
try {
  roster = JSON.parse(readFileSync(process.argv[2] ? resolve(process.argv[2]) : new URL('roster.json', root), 'utf8'));
} catch (e) {
  console.error(`roster.json does not parse: ${e.message}`);
  process.exit(1);
}

const benchSrc = html.match(/const BENCH=(\{.*?\});/);
if (!benchSrc) {
  console.error('Could not find the BENCH table in index.html');
  process.exit(1);
}
const BENCH = Function(`return ${benchSrc[1]}`)();
const RAW_RANGE = { arena: [800, 2000] };
const rawRange = k => RAW_RANGE[k] || [0, 100];

const isStr = v => typeof v === 'string' && v.trim() !== '';
const isUrl = v => { try { return ['http:', 'https:'].includes(new URL(v).protocol); } catch { return false; } };
const isDate = v => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(v));

if (!isDate(roster.accessed)) fail('roster', '"accessed" must be a YYYY-MM-DD date');
if (!Array.isArray(roster.models) || roster.models.length < 2) fail('roster', '"models" must list at least two models');

const ids = new Set();
const keys = new Set();
let playable = 0;

for (const [mi, m] of (roster.models || []).entries()) {
  const where = `models[${mi}]${m && m.id ? ` (${m.id})` : ''}`;
  for (const f of ['id', 'name', 'vendor']) if (!isStr(m[f])) fail(where, `"${f}" must be a non-empty string`);
  if (ids.has(m.id)) fail(where, 'duplicate id');
  ids.add(m.id);
  if (!Array.isArray(m.efforts) || !m.efforts.length) { fail(where, '"efforts" must be a non-empty array'); continue; }

  const efforts = new Set();
  for (const [ei, e] of m.efforts.entries()) {
    const ew = `${where}.efforts[${ei}]${e && e.effort ? ` (${e.effort})` : ''}`;
    if (!isStr(e.effort)) fail(ew, '"effort" must be a non-empty string');
    if (efforts.has(e.effort)) fail(ew, 'duplicate effort');
    efforts.add(e.effort);
    keys.add(`${m.id}@${e.effort}`);
    if (!e.scores || typeof e.scores !== 'object') { fail(ew, '"scores" must be an object'); continue; }

    let scored = 0;
    for (const k of Object.keys(BENCH)) {
      if (!(k in e.scores)) { fail(ew, `missing score "${k}" (use null when unpublished)`); continue; }
      const s = e.scores[k];
      if (s === null || s.v == null) continue;
      const sw = `${ew}.scores.${k}`;
      const [lo, hi] = rawRange(k);
      if (typeof s.v !== 'number' || !Number.isFinite(s.v)) fail(sw, `"v" must be a number, got ${JSON.stringify(s.v)}`);
      else if (s.v < lo || s.v > hi) fail(sw, `"v" ${s.v} is outside ${lo}..${hi}`);
      if (!isUrl(s.src)) fail(sw, `"src" must be an http(s) URL, got ${JSON.stringify(s.src)}`);
      if (!isDate(s.date)) fail(sw, `"date" must be YYYY-MM-DD, got ${JSON.stringify(s.date)}`);
      if ('thirdParty' in s && typeof s.thirdParty !== 'boolean') fail(sw, '"thirdParty" must be a boolean');
      for (const f of ['manual', 'verified']) if (f in s && typeof s[f] !== 'boolean') fail(sw, `"${f}" must be a boolean`);
      if ('rank' in s && !(Number.isInteger(s.rank) && s.rank > 0)) fail(sw, '"rank" must be a positive integer');
      scored++;
    }
    for (const k of Object.keys(e.scores)) if (!(k in BENCH)) fail(ew, `unknown score "${k}" (not in BENCH)`);
    if (scored) playable++;
  }
}

if (playable < 2) fail('roster', 'fewer than two fighters have any published score');

if ('aaOrder' in roster) {
  if (!Array.isArray(roster.aaOrder)) fail('aaOrder', 'must be an array');
  else {
    const seen = new Set();
    for (const k of roster.aaOrder) {
      if (!keys.has(k)) fail('aaOrder', `"${k}" is not a model@effort in the roster`);
      if (seen.has(k)) fail('aaOrder', `"${k}" is listed twice`);
      seen.add(k);
    }
  }
}

if (errors.length) {
  console.error(`roster.json: ${errors.length} problem(s)`);
  for (const e of errors) console.error(`  - ${e}`);
  process.exit(1);
}
console.log(`roster.json OK: ${roster.models.length} models, ${keys.size} model/effort entries, ${playable} playable`);
