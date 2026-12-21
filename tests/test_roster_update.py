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

import roster_update as ru

FIXTURE = os.path.join(HERE, "fixtures", "aa-free-models.json")
BASELINE = os.path.join(HERE, "fixtures", "roster-baseline.json")
TODAY = "2026-11-11"


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class RosterUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BASELINE, encoding="utf-8") as f:
            cls.raw = f.read()
        with open(ru.INDEX, encoding="utf-8") as f:
            cls.html = f.read()
        cls.fixture = load(FIXTURE)
        cls.synthetic = [r for r in cls.fixture["data"] if r.get("_synthetic")]
        cls.real = rows_from_roster(json.loads(cls.raw))
        cls.all_rows = cls.real + cls.synthetic
        cls.meta = {"tier": "free", "intelligence_index_version": 5, "endpoint": ru.API_BASE + "/free"}

    def setUp(self):
        self.roster = json.loads(self.raw)
        self.sync = {"newModelsSince": "2026-11-10", "maxNewModels": 8, "ignore": {"ids": [], "names": []}, "ids": {}}

    def test_every_creator_mapping_has_a_vendor_tile(self):
        vendors = ru.page_tables(self.html)[2]
        missing = sorted(set(ru.VENDOR_BY_CREATOR.values()) - vendors)
        self.assertEqual(missing, [])

    def run_plan(self, rows, roster=None, sync=None):
        return ru.plan(roster or self.roster, sync or self.sync, rows, self.meta, TODAY, self.html)

    def real_rows(self):
        return copy.deepcopy(self.real)

    def test_roster_round_trips_byte_for_byte(self):
        with open(ru.ROSTER, encoding="utf-8") as f:
            live = f.read()
        self.assertEqual(ru.dump_roster(json.loads(live)), live)
        self.assertEqual(ru.dump_roster(json.loads(self.raw)), self.raw)

    def test_variants_without_an_index_match_by_score_quote(self):
        live = load(ru.ROSTER)
        names = ru.roster_aa_names(live)
        expected = {
            "Gemma 4 31B (Non-reasoning)": "gemma-4-31b@non-reasoning",
            "Mistral Small 4 (Non-reasoning)": "mistral-small-4@non-reasoning",
            "gpt-oss-120b (Low)": "gpt-oss-120b@low",
        }
        for name, key in expected.items():
            self.assertEqual(names.get(name), key)
        rows = [{"id": f"aa-{key}", "name": name, "release_date": "2025-08-05",
                 "evaluations": {"gpqa_diamond": 0.5, "hle": 0.05}} for name, key in expected.items()]
        result = self.run_plan(rows, roster=live)
        self.assertEqual(result["report"]["conflicts"], [])
        self.assertEqual(sorted(c["key"] for c in result["report"]["changed"] if c["score"] == "gpqa"), sorted(expected.values()))

    def test_roster_batch_creators_map_to_vendor_keys(self):
        cases = {
            "Thinking Machines": "thinkingmachines",
            "Xiaomi": "xiaomi",
            "InclusionAI": "inclusionai",
            "StepFun": "stepfun",
            "Sapiens AI": "sapiens",
            "Nanbeige": "nanbeige",
            "NVIDIA": "nvidia",
            "LG AI Research": "lg",
            "Institute of Foundation Models": "ifm",
            "MBZUAI Institute of Foundation Models": "ifm",
            "Reflection": "reflection",
            "Apodex": "apodex",
            "Cohere": "cohere",
            "IBM": "ibm",
        }
        vendor_keys = ru.page_tables(self.html)[2]
        for name, key in cases.items():
            self.assertIn(key, vendor_keys)
            for variant in (name, name.lower(), name.upper(), f"  {name} "):
                self.assertEqual(ru.vendor_for({"name": variant}), (key, True), variant)

    def test_split_name(self):
        self.assertEqual(ru.split_name("Claude Opus 5.5 (Max, Default Fallback)"), ("Claude Opus 5.5", "max", "Max"))
        self.assertEqual(ru.split_name("GPT-6 Luna (Non-reasoning)")[:2], ("GPT-6 Luna", "non-reasoning"))
        self.assertEqual(ru.split_name("Qwen3.8 Max (0902)")[:2], ("Qwen3.8 Max", "default"))
        self.assertEqual(ru.split_name("MiniMax-M3")[:2], ("MiniMax-M3", "default"))
        self.assertEqual(ru.split_name("Grok 4.7 (Xhigh)")[:2], ("Grok 4.7", "xhigh"))

    def test_no_new_models_means_no_change(self):
        rows = [{**r, "id": None} for r in self.real_rows()]
        result = self.run_plan(rows)
        self.assertFalse(result["changed"])
        self.assertEqual(result["entries"], [])
        self.assertEqual(ru.dump_roster(result["roster"]), self.raw)

    def test_new_model_and_variant_are_added(self):
        result = self.run_plan(self.all_rows)
        keys = [e["key"] for e in result["entries"]]
        self.assertEqual(sorted(keys), ["fixture-nova-2@high", "fixture-nova-2@low", "glm-5-3@minimal"])
        out = result["roster"]
        nova = next(m for m in out["models"] if m["id"] == "fixture-nova-2")
        self.assertEqual(nova["vendor"], "fixture-labs")
        self.assertEqual(nova["released"], "2026-11-12")
        self.assertEqual([e["effort"] for e in nova["efforts"]], ["high", "low"])
        bench = ru.page_tables(self.html)[0]
        for e in nova["efforts"]:
            self.assertEqual(set(e["scores"]), set(bench))
            aai = e["scores"]["aai"]
            self.assertTrue(aai["thirdParty"])
            self.assertEqual(aai["date"], TODAY)
            self.assertIn('"name":"Fixture Nova 2', aai["quote"])
            self.assertTrue(all(e["scores"][k] is None for k in bench if k != "aai"))
        glm = next(m for m in out["models"] if m["id"] == "glm-5-3")
        before = next(m for m in self.roster["models"] if m["id"] == "glm-5-3")
        self.assertEqual([e["effort"] for e in glm["efforts"]], [e["effort"] for e in before["efforts"]] + ["minimal"])

    def test_aa_order_insertion_keeps_descending_index(self):
        out = self.run_plan(self.all_rows)["roster"]
        vals = {f"{m['id']}@{e['effort']}": ru.aa_vraw(e) for m in out["models"] for e in out_efforts(m)}
        seq = [vals[k] for k in out["aaOrder"]]
        self.assertEqual(seq, sorted(seq, reverse=True))
        self.assertIn("fixture-nova-2@high", out["aaOrder"])
        self.assertEqual(len(out["aaOrder"]), len(self.roster["aaOrder"]) + 3)

    def test_skips_old_unscored_ignored_and_conflicting(self):
        result = self.run_plan(self.all_rows)
        ids = {m["id"] for m in result["roster"]["models"]}
        self.assertNotIn("old-fixture-1", ids)
        self.assertNotIn("fixture-ghost", ids)
        self.assertIn("Fixture Ghost", result["report"]["noScore"])
        self.assertEqual([c["key"] for c in result["report"]["conflicts"]], ["claude-fable-5-2@max"])
        sync = copy.deepcopy(self.sync)
        sync["ignore"]["names"] = ["Fixture Nova 2"]
        again = self.run_plan(self.all_rows, sync=sync)
        self.assertNotIn("fixture-nova-2", {m["id"] for m in again["roster"]["models"]})

    def test_changed_index_is_applied_and_reordered(self):
        rows = copy.deepcopy(self.real_rows())
        row = next(r for r in rows if r["name"] == "Grok 4.7 (Low)")
        row["evaluations"]["artificial_analysis_intelligence_index"] = 41.0
        result = self.run_plan(rows)
        self.assertTrue(result["changed"])
        self.assertEqual([c["key"] for c in result["report"]["changed"]], ["grok-4-7@low"])
        grok = next(m for m in result["roster"]["models"] if m["id"] == "grok-4-7")
        low = next(e for e in grok["efforts"] if e["effort"] == "low")
        self.assertEqual((low["scores"]["aai"]["v"], low["scores"]["aai"]["vRaw"], low["scores"]["aai"]["date"]), (41, 41.0, TODAY))
        self.assertNotIn("rank", low["scores"]["aai"])
        out = result["roster"]
        vals = {f"{m['id']}@{e['effort']}": ru.aa_vraw(e) for m in out["models"] for e in m["efforts"]}
        seq = [vals[k] for k in out["aaOrder"]]
        self.assertEqual(seq, sorted(seq, reverse=True))
        body = ru.pr_body(result, TODAY)
        self.assertIn("| `grok-4-7@low` | `aai` | 31 | 41 |", body)
        self.assertIn("needs-enrichment", body)

    def test_changed_index_on_a_manual_score_is_kept(self):
        roster = json.loads(self.raw)
        grok = next(m for m in roster["models"] if m["id"] == "grok-4-7")
        low = next(e for e in grok["efforts"] if e["effort"] == "low")
        low["scores"]["aai"]["manual"] = True
        rows = copy.deepcopy(self.real_rows())
        next(r for r in rows if r["name"] == "Grok 4.7 (Low)")["evaluations"]["artificial_analysis_intelligence_index"] = 41.0
        result = self.run_plan(rows, roster=roster)
        self.assertFalse(result["changed"])
        self.assertEqual(result["apiChanges"][0]["status"], "kept-manual")
        self.assertIn("marked manual and was kept", ru.pr_body(result, TODAY))

    def test_ids_are_learned_and_second_run_is_a_no_op(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        roster_path, sync_path = os.path.join(tmp, "roster.json"), os.path.join(tmp, "aa-sync.json")
        shutil.copy(BASELINE, roster_path)
        with open(sync_path, "w", encoding="utf-8") as f:
            f.write(ru.dump_sync(self.sync))
        fixture_path = os.path.join(tmp, "aa.json")
        with open(fixture_path, "w", encoding="utf-8") as f:
            json.dump({**self.fixture, "data": self.all_rows}, f)
        args = ["--fixture", fixture_path, "--roster", roster_path, "--sync", sync_path, "--today", TODAY, "--write", "--pr-body", os.path.join(tmp, "body.md")]
        first = ru.main(args)
        self.assertTrue(first["changed"])
        self.assertEqual(len(load(sync_path)["ids"]), len(self.real_rows()) + 3)
        second = ru.main(args)
        self.assertFalse(second["changed"])
        self.assertEqual(second["entries"], [])
        validator = os.path.join(ROOT, "tests", "validate-roster.mjs")
        if shutil.which("node"):
            done = subprocess.run(["node", validator, roster_path], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_renamed_model_still_matches_by_id(self):
        tmp_sync = copy.deepcopy(self.sync)
        rows = copy.deepcopy(self.real_rows())
        first = self.run_plan(rows, sync=tmp_sync)
        rows[0]["name"] = rows[0]["name"].replace("Claude", "Claude AI")
        second = self.run_plan(rows, sync=first["sync"])
        self.assertFalse(second["changed"])

    def test_api_style_labels_match_existing_entries(self):
        rows = copy.deepcopy(self.real_rows())
        for r in rows:
            r["name"] = r["name"].replace(", Default Fallback", "").replace("(Max)", "(max)")
        result = self.run_plan(rows)
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["report"]["conflicts"], [])
        self.assertEqual(result["report"]["idsLearned"], len(rows))

    def test_learning_ids_alone_is_not_a_change(self):
        result = self.run_plan(self.real_rows())
        self.assertEqual(result["report"]["idsLearned"], len(self.real))
        self.assertFalse(result["changed"])

    def test_undated_new_model_is_reported_not_added(self):
        row = new_row("Legacy Undated 9", None, 40.0)
        result = self.run_plan(self.real_rows() + [row])
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["report"]["undated"], ["Legacy Undated 9"])
        self.assertIn("Legacy Undated 9", ru.pr_body(result, TODAY))

    def test_unknown_effort_label_is_reported_not_added(self):
        rows = self.real_rows() + [new_row("GLM-5.3 (Preview)", "2026-11-12", 30.0), new_row("Fresh Model (Sep '25)", "2026-11-12", 30.0)]
        result = self.run_plan(rows)
        self.assertEqual(result["entries"], [])
        self.assertEqual(sorted(b["effort"] for b in result["report"]["badEffort"]), ["preview", "sep-'25"])

    def test_two_rows_for_one_pending_variant_add_it_once(self):
        rows = self.real_rows() + [new_row("GLM-5.3 (Minimal)", "2026-11-12", 27.4), new_row("GLM-5.3 (Minimal, Default Fallback)", "2026-11-12", 27.1)]
        result = self.run_plan(rows)
        self.assertEqual([e["key"] for e in result["entries"]], ["glm-5-3@minimal"])
        self.assertEqual(result["roster"]["aaOrder"].count("glm-5-3@minimal"), 1)
        self.assertEqual([c["key"] for c in result["report"]["conflicts"]], ["glm-5-3@minimal"])

    def test_new_variant_of_renamed_model_attaches_to_it(self):
        rows = self.real_rows()
        first = self.run_plan(rows)
        for r in rows:
            r["name"] = r["name"].replace("GLM-5.3", "GLM 5.3")
        rows.append(new_row("GLM 5.3 (Minimal)", "2026-11-12", 27.4))
        second = self.run_plan(rows, sync=first["sync"])
        self.assertEqual([e["key"] for e in second["entries"]], ["glm-5-3@minimal"])

    def test_pro_score_drift_is_reported(self):
        rows = self.real_rows()
        row = next(r for r in rows if r["name"] == "GLM-5.3 (Max)")
        glm = next(m for m in self.roster["models"] if m["id"] == "glm-5-3")
        hle = next(e for e in glm["efforts"] if e["effort"] == "max")["scores"]["aaHle"]
        row["evaluations"]["hle"] = round(hle["v"] / 100 + 0.2, 4)
        result = self.run_plan(rows)
        self.assertEqual([(c["key"], c["score"]) for c in result["report"]["changed"]], [("glm-5-3@max", "aaHle")])

    def test_pipe_in_a_name_is_escaped(self):
        result = self.run_plan(self.real_rows() + [new_row("Pipe | Model (High)", "2026-11-12", 33.0)])
        self.assertIn("Pipe \\| Model (High)", ru.pr_body(result, TODAY))

    def test_placeholder_icon_is_flagged(self):
        body = ru.pr_body(self.run_plan(self.all_rows), TODAY)
        self.assertIn("generic initials placeholder", body)
        self.assertIn("`glm-5-3@minimal`", body)


def new_row(name, released, aai):
    return {"id": f"new-{name}", "name": name, "slug": name.lower(), "release_date": released,
            "model_creator": {"id": "fixture-labs", "name": "Fixture Labs"},
            "evaluations": {"artificial_analysis_intelligence_index": aai}}


def rows_from_roster(roster):
    rows = []
    for name, key in sorted(ru.roster_aa_names(roster).items()):
        m = next(x for x in roster["models"] if x["id"] == key.split("@")[0])
        e = next(x for x in m["efforts"] if x["effort"] == key.split("@")[1])
        rows.append({"id": f"roster-{key}", "name": name, "slug": m["id"], "release_date": m.get("released"),
                     "model_creator": {"id": m["vendor"], "name": m["vendor"]},
                     "evaluations": {"artificial_analysis_intelligence_index": ru.aa_vraw(e)}})
    return rows


def out_efforts(m):
    return [e for e in m["efforts"] if e["scores"].get("aai")]


if __name__ == "__main__":
    unittest.main()
