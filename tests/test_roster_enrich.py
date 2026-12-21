import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import roster_enrich as re_
import roster_update as ru

BASELINE = os.path.join(HERE, "fixtures", "roster-baseline.json")
API_FIXTURE = os.path.join(HERE, "fixtures", "aa-free-models.json")
PAGE = os.path.join(HERE, "fixtures", "aa-leaderboard.html")
TODAY = "2026-11-12"


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def score(v, src="https://example.com/s", **kw):
    return {"v": v, "src": src, "date": TODAY, "quote": "fixture", "thirdParty": True, **kw}


def entry(roster, key):
    return re_.entry_map(roster)[key]


class MergeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(ru.INDEX, encoding="utf-8") as f:
            cls.bench = ru.page_tables(f.read())[0]
        with open(BASELINE, encoding="utf-8") as f:
            cls.raw = f.read()

    def setUp(self):
        self.roster = json.loads(self.raw)
        self.key = "glm-5-3@max"

    def test_api_beats_routine_beats_existing(self):
        src = [{"tier": "routine", "entries": {self.key: {"gpqa": score(70.0, "https://r")}}},
               {"tier": "api", "entries": {self.key: {"gpqa": score(71.0, "https://a", quote="Artificial Analysis API /api/v2/language/models: x")}}}]
        out, changes = re_.merge(self.roster, src, self.bench)
        self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["src"], "https://a")
        self.assertEqual([c["tier"] for c in changes], ["api"])
        roster = copy.deepcopy(out)
        out2, changes2 = re_.merge(roster, [{"tier": "routine", "entries": {self.key: {"gpqa": score(60.0)}}}], self.bench)
        self.assertEqual(entry(out2, self.key)["scores"]["gpqa"]["v"], 71.0)
        self.assertEqual([c["status"] for c in changes2], ["kept-higher"])

    def test_routine_never_replaces_an_api_value(self):
        api = score(50.0, quote="Artificial Analysis API /api/v2/language/models/free: x")
        entry(self.roster, self.key)["scores"]["gpqa"] = api
        out, changes = re_.merge(self.roster, [{"tier": "routine", "entries": {self.key: {"gpqa": score(55.0)}}}], self.bench)
        self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["v"], 50.0)
        self.assertEqual(changes[0]["status"], "kept-higher")

    def test_routine_replaces_a_hand_set_value(self):
        entry(self.roster, self.key)["scores"]["gpqa"] = score(50.0, "https://artificialanalysis.ai/evaluations/gpqa-diamond")
        out, changes = re_.merge(self.roster, [{"tier": "routine", "entries": {self.key: {"gpqa": score(55.0)}}}], self.bench)
        self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["v"], 55.0)
        self.assertEqual((changes[0]["status"], changes[0]["old"], changes[0]["new"]), ("changed", 50.0, 55.0))

    def test_routine_never_replaces_a_vendor_value(self):
        entry(self.roster, self.key)["scores"]["gpqa"] = score(50.0, "https://openai.com/index/x")
        out, changes = re_.merge(self.roster, [{"tier": "routine", "entries": {self.key: {"gpqa": score(55.0, "https://artificialanalysis.ai/x")}}}], self.bench)
        self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["v"], 50.0)
        self.assertEqual(changes[0]["status"], "kept-higher")
        out, changes = re_.merge(self.roster, [{"tier": "api", "entries": {self.key: {"gpqa": score(55.0)}}}], self.bench)
        self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["v"], 55.0)

    def test_manual_and_verified_values_are_protected(self):
        for flag in ("manual", "verified"):
            roster = json.loads(self.raw)
            entry(roster, self.key)["scores"]["gpqa"] = score(50.0, **{flag: True})
            out, changes = re_.merge(roster, [{"tier": "api", "entries": {self.key: {"gpqa": score(90.0)}}}], self.bench)
            self.assertEqual(entry(out, self.key)["scores"]["gpqa"]["v"], 50.0)
            self.assertEqual(changes[0]["status"], "kept-manual")
            self.assertIn("kept: marked manual", re_.diff_markdown(changes))

    def test_missing_values_stay_absent(self):
        before = copy.deepcopy(entry(self.roster, self.key)["scores"])
        src = [{"tier": "api", "entries": {self.key: {"swe": None, "hle": {"v": None}, "notABench": score(5.0)}}}]
        out, changes = re_.merge(self.roster, src, self.bench)
        self.assertEqual(entry(out, self.key)["scores"], before)
        self.assertEqual(changes, [])
        self.assertEqual(ru.dump_roster(out), self.raw)

    def test_unchanged_value_keeps_its_date_and_is_idempotent(self):
        old = entry(self.roster, self.key)["scores"]["aai"]
        same = score(old["v"], vRaw=old["vRaw"], date="2030-01-01")
        out, changes = re_.merge(self.roster, [{"tier": "api", "entries": {self.key: {"aai": same}}}], self.bench)
        self.assertEqual(changes, [])
        self.assertEqual(ru.dump_roster(out), self.raw)
        src = [{"tier": "routine", "entries": {self.key: {"gpqa": score(61.0)}}}]
        once, _ = re_.merge(self.roster, src, self.bench)
        twice, changes2 = re_.merge(once, src, self.bench)
        self.assertEqual(ru.dump_roster(once), ru.dump_roster(twice))
        self.assertEqual(changes2, [])

    def test_changed_value_keeps_src_and_date_and_flags_large_jumps(self):
        entry(self.roster, self.key)["scores"]["gpqa"] = score(20.0, "https://artificialanalysis.ai/evaluations/gpqa-diamond")
        out, changes = re_.merge(self.roster, [{"tier": "routine", "entries": {self.key: {"gpqa": score(95.0, "https://new", date="2026-12-01")}}}], self.bench)
        s = entry(out, self.key)["scores"]["gpqa"]
        self.assertEqual((s["src"], s["date"]), ("https://new", "2026-12-01"))
        self.assertTrue(changes[0]["large"])
        self.assertIn("large jump", re_.diff_markdown(changes))

    def test_unknown_entry_is_reported_not_created(self):
        out, changes = re_.merge(self.roster, [{"tier": "api", "entries": {"nope@high": {"gpqa": score(5.0)}}}], self.bench)
        self.assertEqual(ru.dump_roster(out), self.raw)
        self.assertEqual(changes[0]["status"], "no-entry")


class EnrichTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.base = os.path.join(self.tmp, "base.json")
        self.pr = os.path.join(self.tmp, "roster.json")
        self.sync = os.path.join(self.tmp, "aa-sync.json")
        shutil.copy(BASELINE, self.base)
        shutil.copy(BASELINE, self.pr)
        with open(self.sync, "w", encoding="utf-8") as f:
            f.write(ru.dump_sync({"newModelsSince": "2026-11-10", "maxNewModels": 8, "ignore": {"ids": [], "names": []}, "ids": {}}))
        fixture = load(API_FIXTURE)
        real = [{"id": None, "name": n, "release_date": "2026-01-01", "evaluations": {"artificial_analysis_intelligence_index": ru.aa_vraw(e)}}
                for n, k in ru.roster_aa_names(load(BASELINE)).items() for e in [re_.entry_map(load(BASELINE))[k]] if ru.aa_vraw(e) is not None]
        api = os.path.join(self.tmp, "api.json")
        with open(api, "w", encoding="utf-8") as f:
            json.dump({**fixture, "data": real + [r for r in fixture["data"] if r.get("_synthetic")]}, f)
        ru.main(["--fixture", api, "--roster", self.pr, "--sync", self.sync, "--today", TODAY, "--write", "--pr-body", os.path.join(self.tmp, "body.md")])
        self.section = os.path.join(self.tmp, "section.md")

    def run_enrich(self):
        re_.main(["enrich", "--roster", self.pr, "--base", self.base, "--aa-html", PAGE, "--write", "--section", self.section, "--today", TODAY])
        with open(self.section, encoding="utf-8") as f:
            return f.read()

    def test_stage_two_fills_only_new_entries_and_is_idempotent(self):
        before = load(self.pr)
        text = self.run_enrich()
        after = load(self.pr)
        high = entry(after, "fixture-nova-2@high")["scores"]
        self.assertEqual((high["aaHle"]["v"], high["gpqa"]["v"]), (31.2, 80.1))
        self.assertIn('"humanitys-last-exam":0.31234', high["aaHle"]["quote"])
        self.assertEqual(high["aaHle"]["date"], TODAY)
        low = entry(after, "fixture-nova-2@low")["scores"]
        self.assertEqual(low["aaHle"]["v"], 12.0)
        self.assertIsNone(low["gpqa"])
        self.assertIsNone(high["arena"])
        self.assertEqual(high["aai"]["rank"], 1 + sum(1 for r in re_.parse_leaderboard(open(PAGE, encoding="utf-8").read()) if (r.get("intelligenceIndex") or -1) > 52.4))
        self.assertIn("AA rank shown on the fighter cards", text)
        for key, e in re_.entry_map(before).items():
            if key.startswith("fixture-nova-2") or key == "glm-5-3@minimal":
                continue
            self.assertEqual(e, re_.entry_map(after)[key])
        self.assertTrue(text.startswith(re_.MARK_START))
        self.assertIn("| `fixture-nova-2@high` | `aaHle` | — | 31.2 |", text)
        self.assertIn("`glm-5-3@minimal`: `arena`", text)
        with open(self.pr, encoding="utf-8") as f:
            first = f.read()
        self.run_enrich()
        with open(self.pr, encoding="utf-8") as f:
            self.assertEqual(f.read(), first)
        self.assertEqual(ru.dump_roster(json.loads(first)), first)
        if shutil.which("node"):
            done = subprocess.run(["node", os.path.join(ROOT, "tests", "validate-roster.mjs"), self.pr], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_api_drift_entry_gets_page_scores_and_its_rank_back(self):
        roster = load(self.pr)
        key = "claude-opus-5-5@max"
        aai = entry(roster, key)["scores"]["aai"]
        rank = aai.pop("rank")
        name = re_.re.search(r'"name":"([^"]+)"', aai["quote"]).group(1)
        aai["quote"] = f'Artificial Analysis API /api/v2/language/models/free (intelligence_index_version 5): "name":"{name}","artificial_analysis_intelligence_index":1'

        aai["vRaw"] += 1.0
        with open(self.pr, "w", encoding="utf-8") as f:
            f.write(ru.dump_roster(roster))
        self.assertIn(key, re_.touched_keys(roster, load(self.base)))
        self.run_enrich()
        page_rank = re_.page_ranks(re_.parse_leaderboard(open(PAGE, encoding="utf-8").read()))
        self.assertEqual(entry(load(self.pr), key)["scores"]["aai"]["rank"], page_rank[re_.norm(name)])
        self.assertIsInstance(rank, int)

    def test_splice_replaces_the_block_once(self):
        block = self.run_enrich()
        body = "Stage one body\n"
        once = re_.splice(body, block)
        twice = re_.splice(once, block.replace("Enrichment", "Enrichment again"))
        self.assertEqual(twice.count(re_.MARK_START), 1)
        self.assertIn("Enrichment again", twice)
        self.assertTrue(twice.startswith("Stage one body\n\n"))

    def test_short_page_is_refused(self):
        with self.assertRaises(SystemExit):
            re_.parse_leaderboard('"initialModels":[{"name":"x"}]')


if __name__ == "__main__":
    unittest.main()
