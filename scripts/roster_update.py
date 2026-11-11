#!/usr/bin/env python3
"""Propose new Artificial Analysis models and effort variants for public/roster.json.

Usage:
  AA_API_KEY=... python3 scripts/roster_update.py [--write] [--pr-body FILE]
  python3 scripts/roster_update.py --fixture tests/fixtures/aa-free-models.json

Without --write it only prints what would change. Exit code is 0 either way;
the "changed" line on stdout (and GITHUB_OUTPUT when set) tells the workflow
whether a pull request is needed.
"""

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTER = os.path.join(ROOT, "public", "roster.json")
INDEX = os.path.join(ROOT, "public", "index.html")
SYNC = os.path.join(ROOT, "scripts", "aa-sync.json")

API_BASE = "https://artificialanalysis.ai/api/v2/language/models"
LEADERBOARD = "https://artificialanalysis.ai/leaderboards/models"
HLE_PAGE = "https://artificialanalysis.ai/evaluations/humanitys-last-exam"
GPQA_PAGE = "https://artificialanalysis.ai/evaluations/gpqa-diamond"
USER_AGENT = "dock-brawl-roster-update (+https://github.com/obadasemary/dock-brawl)"

VENDOR_BY_CREATOR = {
    "anthropic": "anthropic",
    "openai": "openai",
    "google": "google",
    "google deepmind": "google",
    "xai": "xai",
    "spacexai": "xai",
    "spacexsi": "xai",
    "deepseek": "deepseek",
    "alibaba": "qwen",
    "qwen": "qwen",
    "moonshot ai": "moonshot",
    "moonshot": "moonshot",
    "kimi": "moonshot",
    "mistral": "mistral",
    "mistral ai": "mistral",
    "z ai": "zai",
    "z.ai": "zai",
    "zhipu ai": "zai",
    "meta": "meta",
    "minimax": "minimax",
    "tencent": "tencent",
    "thinking machines": "thinkingmachines",
    "xiaomi": "xiaomi",
    "inclusionai": "inclusionai",
    "stepfun": "stepfun",
    "sapiens ai": "sapiens",
    "nanbeige": "nanbeige",
    "nvidia": "nvidia",
    "lg ai research": "lg",
    "institute of foundation models": "ifm",
    "mbzuai institute of foundation models": "ifm",
    "reflection": "reflection",
    "apodex": "apodex",
    "cohere": "cohere",
    "ibm": "ibm",
}

EFFORT_ALIASES = {
    "non-reasoning": "non-reasoning",
    "nonreasoning": "non-reasoning",
    "no reasoning": "non-reasoning",
    "x-high": "xhigh",
    "extra high": "xhigh",
    "xhigh": "xhigh",
    "maximum": "max",
}

POWER_JUMP = 0.15
SCORE_EPS = 0.1
MAX_PAGES = 20
DRIFT = (("aai", "artificial_analysis_intelligence_index", 1), ("aaHle", "hle", 100), ("gpqa", "gpqa_diamond", 100))


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dump_roster(roster):
    return json.dumps(roster, indent=1, ensure_ascii=False)


def dump_sync(sync):
    return json.dumps(sync, indent=1, ensure_ascii=False) + "\n"


def page_tables(html):
    bench_src = re.search(r"const BENCH=(\{.*?\});", html)
    if not bench_src:
        raise SystemExit("Could not find the BENCH table in index.html")
    bench = {}
    for key, lo, hi, w in re.findall(r"(\w+):\{lo:([\d.]+),hi:([\d.]+),w:([\d.]+)", bench_src.group(1)):
        bench[key] = {"lo": float(lo), "hi": float(hi), "w": float(w)}
    spd_src = re.search(r"const EFFORT_SPD=\{(.*?)\};", html)
    efforts = set()
    if spd_src:
        efforts = {k.strip("'\"") for k in re.findall(r"('[^']+'|\w+):", spd_src.group(1))}
    vendor_src = re.search(r"const VENDOR=\{(.*?)\n\};", html, re.S)
    vendors = set(re.findall(r"^\s*(\w+):\{label:", vendor_src.group(1), re.M)) if vendor_src else set()
    return bench, efforts, vendors


def stats_for(scores, bench):
    n = {}
    sw = sv = 0.0
    for k, b in bench.items():
        s = scores.get(k)
        if not s or s.get("v") is None:
            continue
        n[k] = min(1.0, max(0.0, (s["v"] - b["lo"]) / (b["hi"] - b["lo"])))
        sw += b["w"]
        sv += b["w"] * n[k]
    if not sw:
        return None
    p = sv / sw
    return {"power": p, "maxHp": round(92 + 16 * p)}


def split_name(name):
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", name.strip())
    if not m:
        return name.strip(), "default", None
    base, label = m.group(1).strip(), m.group(2).strip()
    first = label.split(",")[0].strip()
    if re.fullmatch(r"\d{3,8}", first):
        return base, "default", None
    key = first.lower()
    return base, EFFORT_ALIASES.get(key, key.replace(" ", "-")), first


def slugify(text):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")


def vendor_for(creator):
    name = (creator or {}).get("name") or ""
    key = name.strip().lower()
    if key in VENDOR_BY_CREATOR:
        return VENDOR_BY_CREATOR[key], True
    return slugify(name) or "unknown", False


def roster_aa_names(roster):
    names = {}
    for m in roster["models"]:
        for e in m["efforts"]:
            s = e["scores"].get("aai")
            if s:
                hit = re.search(r'"name":"([^"]+)"', s.get("quote", ""))
            else:
                quotes = [v.get("quote", "") for v in e["scores"].values() if v and "artificialanalysis.ai" in v.get("src", "")]
                hit = next((h for h in (re.search(r'(?:"name":"|for ")([^"]+)"', q) for q in quotes) if h), None)
            if hit:
                names[hit.group(1)] = f"{m['id']}@{e['effort']}"
    return names


def fetch_models(api_key, tier):
    url = API_BASE if tier == "pro" else API_BASE + "/free"
    rows, page, meta = [], 1, {}
    while True:
        req = urllib.request.Request(
            f"{url}?page={page}",
            headers={"x-api-key": api_key, "accept": "application/json", "user-agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = json.load(r)
        except urllib.error.HTTPError as err:
            raise SystemExit(f"Artificial Analysis API {err.code} for {url}: {err.read()[:300]!r}")
        except (urllib.error.URLError, TimeoutError) as err:
            raise SystemExit(f"Artificial Analysis API unreachable at {url}: {err}")
        rows.extend(body.get("data") or [])
        meta = {"tier": body.get("tier"), "intelligence_index_version": body.get("intelligence_index_version"), "endpoint": url}
        pg = body.get("pagination") or {}
        if not pg.get("has_more"):
            return rows, meta
        if page >= MAX_PAGES:
            raise SystemExit(f"Artificial Analysis API still has more pages after {MAX_PAGES}; refusing to diff a partial list")
        page += 1


def score_entries(row, today, endpoint, version, bench):
    ev = row.get("evaluations") or {}
    name = row["name"]
    out = {k: None for k in bench}
    aai = ev.get("artificial_analysis_intelligence_index")
    path = endpoint.replace("https://artificialanalysis.ai", "")
    if aai is not None:
        out["aai"] = {
            "v": round(aai),
            "vRaw": aai,
            "src": LEADERBOARD,
            "date": today,
            "quote": f'Artificial Analysis API {path} (intelligence_index_version {version}): "name":"{name}","artificial_analysis_intelligence_index":{aai}',
            "thirdParty": True,
        }
    hle = ev.get("hle")
    if hle is not None and "aaHle" in bench:
        out["aaHle"] = {
            "v": round(hle * 100, 1),
            "src": HLE_PAGE,
            "date": today,
            "quote": f'Artificial Analysis API {path}: "name":"{name}","hle":{hle}; v is the fraction as a percentage, rounded to 1 dp',
            "thirdParty": True,
        }
    gpqa = ev.get("gpqa_diamond")
    if gpqa is not None and "gpqa" in bench:
        out["gpqa"] = {
            "v": round(gpqa * 100, 1),
            "src": GPQA_PAGE,
            "date": today,
            "quote": f'Artificial Analysis API {path}: "name":"{name}","gpqa_diamond":{gpqa}; v is the fraction as a percentage, rounded to 1 dp (AA run, no vendor figure checked)',
            "thirdParty": True,
        }
    return out


def ignored(row, sync):
    ig = sync.get("ignore") or {}
    base = split_name(row["name"])[0]
    return row.get("id") in (ig.get("ids") or []) or row["name"] in (ig.get("names") or []) or base in (ig.get("names") or [])


def drift(e, row, bench):
    ev = row.get("evaluations") or {}
    out = []
    for key, field, scale in DRIFT:
        old, raw = e["scores"].get(key), ev.get(field)
        if not old or raw is None or key not in bench or "artificialanalysis.ai" not in old.get("src", ""):
            continue
        new = raw if scale == 1 else round(raw * scale, 1)
        was = old.get("vRaw", old["v"])
        if abs(was - new) <= SCORE_EPS:
            continue
        before = stats_for(e["scores"], bench)
        after = stats_for({**e["scores"], key: {"v": new}}, bench)
        out.append({"score": key, "old": was, "new": new,
                    "dPower": (after["power"] - before["power"]) if before and after else None,
                    "hp": (before["maxHp"], after["maxHp"]) if before and after else None})
    return out


def cell(text):
    return str(text).replace("|", "\\|")


def aa_vraw(entry):
    s = entry["scores"].get("aai")
    return s.get("vRaw", s.get("v")) if s else None


def insert_order(roster, key, vraw):
    order = roster.setdefault("aaOrder", [])
    vals = {f"{m['id']}@{e['effort']}": aa_vraw(e) for m in roster["models"] for e in m["efforts"]}
    for i, k in enumerate(order):
        v = vals.get(k)
        if v is not None and v < vraw:
            order.insert(i, key)
            return
    order.append(key)


def plan(roster, sync, rows, meta, today, html):
    bench, known_efforts, known_vendors = page_tables(html)
    by_key = {f"{m['id']}@{e['effort']}": (m, e) for m in roster["models"] for e in m["efforts"]}
    models_by_id = {m["id"]: m for m in roster["models"]}
    name_map = roster_aa_names(roster)
    base_to_model, base_effort = {}, {}
    for n, key in name_map.items():
        base, effort, _ = split_name(n)
        base_to_model.setdefault(base.lower(), key.split("@")[0])
        base_effort.setdefault((base.lower(), effort), key)
        base_effort.setdefault((base.lower(), key.split("@")[1]), key)
    id_map = dict(sync.get("ids") or {})

    matched, claimed = {}, set()
    for i, row in enumerate(rows):
        name, aid = row.get("name"), row.get("id")
        key = id_map.get(aid) if aid else None
        if key is None and name in name_map:
            key = name_map[name]
        if key in by_key and key not in claimed:
            matched[i] = key
            claimed.add(key)
    for i, row in enumerate(rows):
        if i in matched or not row.get("name"):
            continue
        base, effort, _ = split_name(row["name"])
        key = base_effort.get((base.lower(), effort))
        if key in by_key and key not in claimed:
            matched[i] = key
            claimed.add(key)
    for i, key in matched.items():
        base_to_model.setdefault(split_name(rows[i]["name"])[0].lower(), key.split("@")[0])
    endpoint, version = meta.get("endpoint", API_BASE + "/free"), meta.get("intelligence_index_version")

    report = {"variants": [], "models": [], "changed": [], "overflow": [], "conflicts": [], "noScore": [],
              "undated": [], "badEffort": [], "idsLearned": 0}
    new_models, pending = {}, set()

    for i, row in enumerate(rows):
        name = row.get("name")
        if not name:
            continue
        aid = row.get("id")
        key = matched.get(i)
        if key:
            if aid and id_map.get(aid) != key:
                id_map[aid] = key
                report["idsLearned"] += 1
            api = None
            for d in drift(by_key[key][1], row, bench):
                api = api or score_entries(row, today, endpoint, version, bench)
                report["changed"].append({"key": key, "name": name, **d, "scoreObj": api[d["score"]]})
            continue
        if ignored(row, sync):
            continue
        base, effort, label = split_name(name)
        scores = score_entries(row, today, endpoint, version, bench)
        if not any(scores.values()):
            report["noScore"].append(name)
            continue
        if effort not in known_efforts:
            report["badEffort"].append({"name": name, "effort": effort})
            continue
        mid = base_to_model.get(base.lower())
        if mid:
            k = f"{mid}@{effort}"
            if k in by_key or k in pending:
                report["conflicts"].append({"name": name, "key": k})
                continue
            pending.add(k)
            report["variants"].append({"model": models_by_id[mid], "row": row, "effort": effort, "label": label, "scores": scores})
            continue
        rel = row.get("release_date")
        if not rel:
            report["undated"].append(name)
            continue
        if rel < sync.get("newModelsSince", "0000"):
            continue
        new_models.setdefault(base, []).append({"row": row, "effort": effort, "label": label, "scores": scores})

    ranked = sorted(new_models.items(), key=lambda kv: -max((v["scores"]["aai"] or {}).get("vRaw", 0) if v["scores"]["aai"] else 0 for v in kv[1]))
    cap = sync.get("maxNewModels", 8)
    for base, variants in ranked[cap:]:
        report["overflow"].append(base)
    for base, variants in ranked[:cap]:
        mid = slugify(base)
        if mid in models_by_id:
            report["conflicts"].append({"name": base, "key": mid})
            continue
        vendor, mapped = vendor_for(variants[0]["row"].get("model_creator"))
        rels = [v["row"].get("release_date") for v in variants if v["row"].get("release_date")]
        efforts, seen = [], set()
        for v in sorted(variants, key=lambda v: -(v["scores"]["aai"]["vRaw"] if v["scores"]["aai"] else -1)):
            if v["effort"] in seen:
                report["conflicts"].append({"name": v["row"]["name"], "key": f"{mid}@{v['effort']}"})
                continue
            seen.add(v["effort"])
            efforts.append(v)
        report["models"].append({"id": mid, "name": base, "vendor": vendor, "vendorMapped": mapped,
                                 "creator": (variants[0]["row"].get("model_creator") or {}).get("name"),
                                 "released": min(rels) if rels else None, "variants": efforts})

    out = json.loads(json.dumps(roster))
    sync_out = json.loads(json.dumps(sync))
    sync_out["ids"] = dict(sorted(id_map.items(), key=lambda kv: kv[1]))
    added = []

    for v in report["variants"]:
        m = next(x for x in out["models"] if x["id"] == v["model"]["id"])
        m["efforts"].append({"effort": v["effort"], "scores": v["scores"]})
        added.append((m, v))
    for nm in report["models"]:
        m = {"id": nm["id"], "name": nm["name"], "vendor": nm["vendor"], "released": nm["released"],
             "efforts": [{"effort": v["effort"], "scores": v["scores"]} for v in nm["variants"]]}
        out["models"].append(m)
        for v in nm["variants"]:
            added.append((m, v))
    for m, v in added:
        key = f"{m['id']}@{v['effort']}"
        if v["row"].get("id"):
            sync_out["ids"][v["row"]["id"]] = key
        if v["scores"]["aai"]:
            insert_order(out, key, v["scores"]["aai"]["vRaw"])
    sync_out["ids"] = dict(sorted(sync_out["ids"].items(), key=lambda kv: kv[1]))

    import roster_enrich
    api_entries = {}
    for c in report["changed"]:
        api_entries.setdefault(c["key"], {})[c["score"]] = c["scoreObj"]
    out, api_changes = roster_enrich.merge(out, [{"tier": "api", "entries": api_entries}], bench)

    review = []
    entries = []
    for m, v in added:
        key = f"{m['id']}@{v['effort']}"
        st = stats_for(v["scores"], bench)
        missing = [k for k, s in v["scores"].items() if s is None]
        entries.append({"key": key, "model": m, "v": v, "stats": st, "missing": missing})
        siblings = [stats_for(e["scores"], bench) for e in v["model"]["efforts"]] if "model" in v else []
        siblings = [s for s in siblings if s]
        if st and siblings:
            near = min(siblings, key=lambda s: abs(s["power"] - st["power"]))
            if abs(near["power"] - st["power"]) >= POWER_JUMP:
                review.append(f"`{key}`: power {st['power']:.2f} is far from the model's existing efforts (closest {near['power']:.2f}).")
    for nm in report["models"]:
        if not nm["vendorMapped"] or nm["vendor"] not in known_vendors:
            review.append(f"`{nm['id']}`: vendor `{nm['vendor']}` (AA creator \"{nm['creator']}\") has no icon in the page's `VENDOR` table, so it uses the generic initials placeholder. Add a free official mark (Simple Icons) or keep the placeholder.")
        review.append(f"`{nm['id']}`: no `documentedEfforts`; check the vendor's API docs for its effort levels.")
    for c in api_changes:
        if c.get("large"):
            review.append(f"`{c['key']}`: AA now reports {c['field']} {c['new']} (was {c['old']}), a power change of {c['dPower']:+.2f}.")
        if c["status"] == "kept-manual":
            review.append(f"`{c['key']}`: AA now reports {c['field']} {c['new']}, but the roster value {c['old']} is marked manual and was kept.")
    for c in report["conflicts"]:
        review.append(f"AA entry \"{cell(c['name'])}\" maps to `{c['key']}`, which already exists under another AA name (new snapshot or duplicate?). Not added.")
    if report["badEffort"]:
        review.append("Not added, effort label unknown to the page's `EFFORT_SPD`: " + ", ".join(f"\"{cell(b['name'])}\" (`{b['effort']}`)" for b in report["badEffort"]) + ".")
    if report["undated"]:
        review.append("Not added, AA gives no release date so `newModelsSince` can't be applied: " + ", ".join(f"\"{cell(n)}\"" for n in report["undated"][:10]) + (f" and {len(report['undated']) - 10} more" if len(report["undated"]) > 10 else "") + ". Add one by hand if it belongs.")
    if report["overflow"]:
        review.append(f"{len(report['overflow'])} more new model(s) were left out by `maxNewModels`: " + ", ".join(report["overflow"]) + ".")

    changed = dump_roster(out) != dump_roster(roster)
    return {"roster": out, "sync": sync_out, "changed": changed, "entries": entries, "review": review, "report": report, "meta": meta, "bench": bench, "apiChanges": api_changes}


def fmt(v):
    return "—" if v is None else (f"{v:g}" if isinstance(v, (int, float)) else str(v))


def pr_body(result, today):
    r, meta = result["report"], result["meta"]
    lines = [f"Automated roster update from the [Artificial Analysis]({LEADERBOARD}) API (`{meta.get('endpoint', '').replace('https://artificialanalysis.ai', '')}`, tier `{meta.get('tier')}`, Intelligence Index v{meta.get('intelligence_index_version')}), fetched {today}.", ""]
    if result["entries"]:
        lines += ["## New fighters", "", "| Entry | AA name | AA Intelligence Index | Other scores | HP / power |", "| --- | --- | --- | --- | --- |"]
        for e in result["entries"]:
            s = e["v"]["scores"]
            aai = s.get("aai")
            others = ", ".join(f"{k} {fmt(s[k]['v'])}" for k in s if k != "aai" and s[k]) or "none published here"
            hp = f"{e['stats']['maxHp']} / {e['stats']['power']:.2f}" if e["stats"] else "unplayable"
            lines.append(f"| `{e['key']}` | {cell(e['v']['row']['name'])} | [{fmt(aai['v'])}]({aai['src']}) (raw {fmt(aai['vRaw'])}) | {others} | {hp} |" if aai else
                         f"| `{e['key']}` | {cell(e['v']['row']['name'])} | — | {others} | {hp} |")
        lines.append("")
        missing = sorted({k for e in result["entries"] for k in e["missing"]})
        lines += [f"Left `null` (not published by this source): {', '.join(f'`{k}`' for k in missing)}. Vendor cards and LMArena are not checked by this job.", ""]
    if r["idsLearned"]:
        lines += [f"Also records {r['idsLearned']} Artificial Analysis model id(s) for existing entries in `scripts/aa-sync.json`, so later runs match by id instead of name.", ""]
    if result["apiChanges"]:
        import roster_enrich
        lines += ["## Changed scores on existing entries", "", "Applied from the API unless the roster value is marked `manual`.", "", roster_enrich.diff_markdown(result["apiChanges"]), ""]
    if result["review"]:
        lines += ["## Needs human review", ""] + [f"- {x}" for x in result["review"]] + [""]
    if result["entries"] or result["apiChanges"]:
        lines += ["Label `needs-enrichment`: the Mac routine (`scripts/roster_enrich_pr.sh`) adds AA leaderboard-page scores for the new entries and swaps the label for `enriched`.", ""]
    lines += ["To stop a model from being proposed again, add its AA name or id to `ignore` in `scripts/aa-sync.json`.",
              "", "Data: [Artificial Analysis](https://artificialanalysis.ai/). This PR was opened by `.github/workflows/roster-update.yml`; review and merge it by hand."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fixture", help="read the API response from this JSON file instead of the network")
    ap.add_argument("--write", action="store_true", help="write roster.json and aa-sync.json")
    ap.add_argument("--pr-body", help="write the pull request body here")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    ap.add_argument("--roster", default=ROSTER)
    ap.add_argument("--sync", default=SYNC)
    ap.add_argument("--tier", default=os.environ.get("AA_TIER", "free"), choices=["free", "pro"])
    args = ap.parse_args(argv)

    with open(args.roster, encoding="utf-8") as f:
        raw = f.read()
    roster = json.loads(raw)
    if dump_roster(roster) != raw:
        raise SystemExit("roster.json does not round-trip byte for byte; refusing to rewrite it")
    sync = load_json(args.sync)
    with open(INDEX, encoding="utf-8") as f:
        html = f.read()

    if args.fixture:
        body = load_json(args.fixture)
        rows = body.get("data") or []
        meta = {"tier": body.get("tier"), "intelligence_index_version": body.get("intelligence_index_version"),
                "endpoint": API_BASE + ("" if args.tier == "pro" else "/free")}
    else:
        key = os.environ.get("AA_API_KEY")
        if not key:
            raise SystemExit("AA_API_KEY is not set")
        rows, meta = fetch_models(key, args.tier)

    result = plan(roster, sync, rows, meta, args.today, html)
    body = pr_body(result, args.today)
    if args.pr_body:
        with open(args.pr_body, "w", encoding="utf-8") as f:
            f.write(body)
    if args.write and result["changed"]:
        with open(args.roster, "w", encoding="utf-8") as f:
            f.write(dump_roster(result["roster"]))
        with open(args.sync, "w", encoding="utf-8") as f:
            f.write(dump_sync(result["sync"]))
    n = len(result["entries"])
    print(f"fetched {len(rows)} AA rows; {n} new entr{'y' if n == 1 else 'ies'}, {len(result['report']['changed'])} changed score(s), {len(result['review'])} review note(s)")
    print(f"changed={'true' if result['changed'] else 'false'}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if result['changed'] else 'false'}\n")
    if not args.pr_body:
        sys.stdout.write("\n" + body)
    return result


if __name__ == "__main__":
    main()
