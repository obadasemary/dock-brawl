#!/usr/bin/env python3
"""Merge benchmark scores from several sources into public/roster.json.

Usage:
  python3 scripts/roster_enrich.py enrich --base BASE_ROSTER [--fetch | --aa-html FILE] [--write] [--section FILE]
  python3 scripts/roster_enrich.py enrich --keys model@effort[,..] --aa-html FILE
  python3 scripts/roster_enrich.py splice --body FILE --section FILE

Priority per field: api > vendor-sourced existing values > routine >
other existing values. A score marked
"manual": true or "verified": true is never replaced. A source that has no
value for a field leaves it as it is.
"""

import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import roster_update as ru

PRIORITY = {"api": 4, "vendor": 3, "routine": 2, "existing": 1}
AA_HOST = "artificialanalysis.ai"
LEADERBOARD = ru.LEADERBOARD
ROBOTS = "https://artificialanalysis.ai/robots.txt"
USER_AGENT = "dock-brawl-roster-enrich (+https://github.com/obadasemary/dock-brawl)"
FETCH_DELAY = 2.0
FIELD_JUMP = 0.25
MARK_START = "<!-- roster-enrich:start -->"
MARK_END = "<!-- roster-enrich:end -->"
ROUTINE_FIELDS = (("aaHle", "humanitys-last-exam", "Humanity's Last Exam", "https://artificialanalysis.ai/evaluations/humanitys-last-exam"),
                  ("gpqa", "gpqa-diamond", "GPQA Diamond", "https://artificialanalysis.ai/evaluations/gpqa-diamond"))
NOT_FETCHED = {
    "arena": "arena.ai answers scripts with a bot challenge",
    "swe": "vendor pages, needs a hand check",
    "hle": "vendor pages, needs a hand check",
    "hleT": "vendor pages, needs a hand check",
    "aime": "vendor pages, needs a hand check",
}


def protected(score):
    return bool(score) and (score.get("manual") is True or score.get("verified") is True)


def existing_tier(score):
    if score.get("quote", "").startswith("Artificial Analysis API"):
        return "api"
    host = urllib.parse.urlparse(score.get("src", "")).hostname or ""
    if host and host != AA_HOST and not host.endswith("." + AA_HOST):
        return "vendor"
    return "existing"


def entry_map(roster):
    return {f"{m['id']}@{e['effort']}": e for m in roster["models"] for e in m["efforts"]}


def merge(roster, sources, bench):
    out = json.loads(json.dumps(roster))
    entries = entry_map(out)
    best = {}
    for source in sources:
        rank = PRIORITY[source["tier"]]
        for key, fields in (source.get("entries") or {}).items():
            for field, score in fields.items():
                if not score or score.get("v") is None or field not in bench:
                    continue
                cur = best.get((key, field))
                if cur is None or rank > PRIORITY[cur[0]]:
                    best[(key, field)] = (source["tier"], score)
    changes = []
    aai_moved = []
    for (key, field), (tier, score) in sorted(best.items()):
        e = entries.get(key)
        if e is None:
            changes.append({"key": key, "field": field, "old": None, "new": score["v"], "src": score["src"], "tier": tier, "status": "no-entry"})
            continue
        old = e["scores"].get(field)
        row = {"key": key, "field": field, "old": old["v"] if old else None, "new": score["v"], "src": score["src"], "tier": tier}
        if old:
            same = abs(old.get("vRaw", old["v"]) - score.get("vRaw", score["v"])) <= ru.SCORE_EPS
            if same:
                continue
            if protected(old):
                changes.append({**row, "status": "kept-manual"})
                continue
            if PRIORITY[existing_tier(old)] > PRIORITY[tier]:
                changes.append({**row, "status": "kept-higher"})
                continue
        before = ru.stats_for(e["scores"], bench)
        e["scores"][field] = dict(score)
        after = ru.stats_for(e["scores"], bench)
        d = (after["power"] - (before["power"] if before else 0.0)) if after else None
        b = bench[field]
        jump = abs(score["v"] - old["v"]) / (b["hi"] - b["lo"]) if old else 0.0
        changes.append({**row, "status": "changed" if old else "added", "dPower": d,
                        "large": jump >= FIELD_JUMP or (d is not None and abs(d) >= ru.POWER_JUMP)})
        if field == "aai":
            aai_moved.append(key)
    for key in aai_moved:
        order = out.get("aaOrder")
        if order is not None and key in order:
            order.remove(key)
            ru.insert_order(out, key, ru.aa_vraw(entries[key]))
    return out, changes


def diff_markdown(changes):
    rows = [c for c in changes if c["status"] != "no-entry"]
    if not rows:
        return "No score changes."
    lines = ["| Entry | Field | Before | After | Source | Note |", "| --- | --- | --- | --- | --- | --- |"]
    for c in sorted(rows, key=lambda c: (c["key"], c["field"])):
        note = {"kept-manual": "kept: marked manual", "kept-higher": "kept: higher-priority source"}.get(c["status"], "")
        if c.get("large"):
            note = f"⚠️ large jump (power {c['dPower']:+.3f})"
        elif c.get("dPower") is not None:
            note = f"power {c['dPower']:+.3f}"
        lines.append(f"| `{c['key']}` | `{c['field']}` | {ru.fmt(c['old'])} | {ru.fmt(c['new'])} | [{c['tier']}]({c['src']}) | {note} |")
    return "\n".join(lines)


def norm(name):
    return re.sub(r"\s+", " ", name.lower().replace(", default fallback", "")).strip()


def parse_leaderboard(html):
    text = html.replace('\\"', '"')
    i = text.find('"initialModels":')
    if i < 0:
        raise SystemExit("Leaderboard page has no initialModels data")
    rows, _ = json.JSONDecoder().raw_decode(text[i + len('"initialModels":'):])
    if len(rows) < 50:
        raise SystemExit(f"Leaderboard page parsed only {len(rows)} rows; refusing to enrich from it")
    return rows


def fetch_leaderboard():
    rp = urllib.robotparser.RobotFileParser(ROBOTS)
    rp.read()
    if not rp.can_fetch(USER_AGENT, LEADERBOARD):
        raise SystemExit(f"robots.txt disallows {LEADERBOARD} for {USER_AGENT}")
    time.sleep(FETCH_DELAY)
    req = urllib.request.Request(LEADERBOARD, headers={"user-agent": USER_AGENT, "accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as err:
        raise SystemExit(f"Could not fetch {LEADERBOARD}: {err}")


def page_ranks(rows):
    ranked = sorted((r for r in rows if r.get("intelligenceIndex") is not None and not r.get("deprecated")),
                    key=lambda r: -r["intelligenceIndex"])
    return {norm(r["name"]): i + 1 for i, r in enumerate(ranked)}


def fill_ranks(roster, keys, rows):
    names = {v: k for k, v in ru.roster_aa_names(roster).items()}
    ranks = page_ranks(rows)
    entries = entry_map(roster)
    filled = []
    for key in keys:
        aai = entries[key]["scores"].get("aai") if key in entries else None
        rank = ranks.get(norm(names.get(key, "")))
        if aai and rank and "rank" not in aai and not protected(aai):
            aai["rank"] = rank
            filled.append({"key": key, "rank": rank})
    return filled


def touched_keys(roster, base):
    old = entry_map(base)
    out = []
    for key, e in entry_map(roster).items():
        if key not in old or e["scores"].get("aai") != old[key]["scores"].get("aai"):
            out.append(key)
    return sorted(out)


def routine_scores(keys, roster, rows, today):
    names = {v: k for k, v in ru.roster_aa_names(roster).items()}
    by_name = {norm(r["name"]): r for r in rows if r.get("name")}
    entries, unmatched = {}, []
    for key in keys:
        aa_name = names.get(key)
        row = by_name.get(norm(aa_name)) if aa_name else None
        if not row:
            unmatched.append(key)
            continue
        fields = {}
        for field, slug, label, chart in ROUTINE_FIELDS:
            raw = (row.get("scores") or {}).get(slug)
            if raw is None:
                continue
            fields[field] = {
                "v": round(raw * 100, 1),
                "src": LEADERBOARD,
                "date": today,
                "quote": f'Leaderboard page data (full precision) for "{row["name"]}": "{slug}":{raw}; v rounded to 1 dp as AA\'s evaluation pages display it; same values back the {label} chart at {chart}',
                "thirdParty": True,
            }
        entries[key] = fields
    return entries, unmatched


def section(changes, keys, unmatched, roster, today, ranks=()):
    entries = entry_map(roster)
    lines = [MARK_START, "## Enrichment (stage 2)", "",
             f"Extra scores for the {len(keys)} new or re-indexed entr{'y' if len(keys) == 1 else 'ies'} in this PR, read on {today} from the public [Artificial Analysis leaderboard]({LEADERBOARD}) page (one request). Priority: API > this routine > existing values; scores marked `manual` are never replaced.", "",
             diff_markdown(changes), ""]
    if ranks:
        lines += ["AA rank shown on the fighter cards, from the page's ranked list: " + ", ".join(f"`{r['key']}` #{r['rank']}" for r in ranks) + ".", ""]
    if unmatched:
        lines += ["Not on the leaderboard page by name, left as they are: " + ", ".join(f"`{k}`" for k in unmatched) + ".", ""]
    gaps = []
    for key in keys:
        e = entries.get(key)
        if not e:
            continue
        miss = [f for f in NOT_FETCHED if e["scores"].get(f) is None]
        if miss:
            gaps.append(f"- `{key}`: " + ", ".join(f"`{f}`" for f in miss))
    if gaps:
        lines += ["Still empty (not fetched by this routine: " + "; ".join(f"`{k}` {v}" for k, v in NOT_FETCHED.items()) + "):", ""] + gaps + [""]
    lines += ["Benchmark data: [Artificial Analysis](https://artificialanalysis.ai/).", MARK_END]
    return "\n".join(lines) + "\n"


def splice(body, block):
    pattern = re.compile(re.escape(MARK_START) + r".*?" + re.escape(MARK_END) + r"\n?", re.S)
    if pattern.search(body):
        return pattern.sub(lambda _: block, body)
    return body.rstrip("\n") + "\n\n" + block


def cmd_enrich(args):
    with open(args.roster, encoding="utf-8") as f:
        raw = f.read()
    roster = json.loads(raw)
    if ru.dump_roster(roster) != raw:
        raise SystemExit("roster.json does not round-trip byte for byte; refusing to rewrite it")
    with open(ru.INDEX, encoding="utf-8") as f:
        bench = ru.page_tables(f.read())[0]
    if args.keys:
        keys = [k.strip() for k in args.keys.split(",") if k.strip()]
    else:
        if not args.base:
            raise SystemExit("--base or --keys is required")
        base = ru.load_json(args.base)
        keys = touched_keys(roster, base)
    if not keys:
        print("no new entries to enrich")
        block = section([], [], [], roster, args.today)
    else:
        if args.aa_html:
            with open(args.aa_html, encoding="utf-8") as f:
                html = f.read()
        else:
            html = fetch_leaderboard()
        rows = parse_leaderboard(html)
        found, unmatched = routine_scores(keys, roster, rows, args.today)
        out, changes = merge(roster, [{"tier": "routine", "entries": found}], bench)
        ranks = [] if args.compare else fill_ranks(out, keys, rows)
        if args.compare:
            for key in keys:
                e = entry_map(roster).get(key)
                for field, _, _, _ in ROUTINE_FIELDS:
                    have = (e["scores"].get(field) or {}).get("v") if e else None
                    page = (found.get(key, {}).get(field) or {}).get("v")
                    print(f"{key:32} {field:6} roster={ru.fmt(have):>6} page={ru.fmt(page):>6} {'match' if have == page else ('page has none' if page is None else 'DIFFERS')}")
        if args.write and ru.dump_roster(out) != raw:
            with open(args.roster, "w", encoding="utf-8") as f:
                f.write(ru.dump_roster(out))
        block = section(changes, keys, unmatched, out, args.today, ranks)
        n = sum(1 for c in changes if c["status"] in ("added", "changed"))
        print(f"enriched {len(keys)} entr{'y' if len(keys) == 1 else 'ies'}: {n} field(s) written, {len(unmatched)} not on the page")
    if args.section:
        with open(args.section, "w", encoding="utf-8") as f:
            f.write(block)
    else:
        sys.stdout.write("\n" + block)


def cmd_splice(args):
    with open(args.body, encoding="utf-8") as f:
        body = f.read()
    with open(args.section, encoding="utf-8") as f:
        block = f.read()
    sys.stdout.write(splice(body, block))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    en = sub.add_parser("enrich")
    en.add_argument("--roster", default=ru.ROSTER)
    en.add_argument("--base", help="roster.json on main; entries missing there are the ones to enrich")
    en.add_argument("--keys", help="comma-separated model@effort keys instead of --base")
    src = en.add_mutually_exclusive_group(required=True)
    src.add_argument("--fetch", action="store_true", help="fetch the AA leaderboard page")
    src.add_argument("--aa-html", help="read the AA leaderboard page from this file")
    en.add_argument("--write", action="store_true")
    en.add_argument("--compare", action="store_true", help="print roster vs page values per field")
    en.add_argument("--section", help="write the PR body section here")
    en.add_argument("--today", default=datetime.date.today().isoformat())
    sp = sub.add_parser("splice")
    sp.add_argument("--body", required=True)
    sp.add_argument("--section", required=True)
    args = ap.parse_args(argv)
    {"enrich": cmd_enrich, "splice": cmd_splice}[args.cmd](args)


if __name__ == "__main__":
    main()
