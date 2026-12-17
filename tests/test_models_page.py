"""The Models page: sourced rows only, vendor claims kept apart from measured results, refresh parsers."""
import copy
import json
import pathlib
from datetime import date

import pytest
import yaml

from eval_agents import models_page as mp
from eval_agents import refresh_models as rm

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOOD = {"schema": 1, "checked": "2026-11-10",
        "models": [{"vendor": "Anthropic", "name": "Claude Opus 5.5", "id": "claude-opus-5-5", "status": "latest",
                    "released": "2026-09-22", "price": "$4 / $20", "source": "https://platform.claude.com/x"}],
        "claims": [{"title": "T", "vendor": "Anthropic", "date": "2026-11-09", "source": "https://www.anthropic.com/x",
                    "models": ["A", "B"], "rows": [{"benchmark": "Bench", "area": "x", "scores": {"A": "1%"}}], "caveats": ["c"]}]}


def test_committed_models_json_validates():
    mp.validate(json.loads((ROOT / "docs" / "data" / "models.json").read_text()))


def test_a_model_without_a_source_is_rejected():
    bad = copy.deepcopy(GOOD)
    bad["models"][0]["source"] = ""
    with pytest.raises(mp.ModelsDataError, match="source"):
        mp.validate(bad)


def test_a_score_for_a_model_not_in_the_table_is_rejected():
    bad = copy.deepcopy(GOOD)
    bad["claims"][0]["rows"][0]["scores"]["Z"] = "9%"
    with pytest.raises(mp.ModelsDataError, match="not in the table"):
        mp.validate(bad)


def test_tested_badge_comes_from_the_published_run_not_the_data():
    pub = {"status": "published", "suites": {"public": {"candidates": {"c": {"model": "claude-opus-5-5"}}}}}
    assert "tested here" in mp.models_section(GOOD, pub)
    assert "tested here" not in mp.models_section(GOOD, {"status": "pending"})


def test_claims_are_labelled_as_vendor_reported_and_say_we_did_not_run_them():
    out = mp.claims_section(GOOD)
    assert "reported by Anthropic" in out and "We ran none of them" in out
    ind = mp.claims_section({"claims": [{**GOOD["claims"][0], "kind": "independent", "vendor": "Artificial Analysis"}]})
    assert ">independent<" in ind and "reported by Artificial Analysis" not in ind


def test_missing_score_renders_a_dash_not_a_zero():
    assert "<td>—</td>" in mp.claims_section(GOOD)


ANTHROPIC_MD = """---
title: Claude Fable 5.2
---

**Latest.** Released November 9, 2026.

Model ID: `claude-fable-5-2`

Context window: 1M tokens · Max output: 128K tokens · Input pricing: $8 / MTok · Output pricing: $40 / MTok
[x](/docs/en/models/mythos-5-2/overview)
"""


def test_parse_anthropic_reads_id_status_date_and_price():
    r = rm.parse_anthropic(ANTHROPIC_MD, "fable-5-2")
    assert (r["id"], r["status"], r["released"], r["price"]) == ("claude-fable-5-2", "latest", "2026-11-09", "$8 / $40")


def test_parse_anthropic_handles_from_prices_and_restricted_models():
    md = ANTHROPIC_MD.replace("**Latest.**", "**Verification required.**").replace("$8 / MTok", "From $0.10 / MTok").replace("$40 / MTok", "From $0.50 / MTok")
    r = rm.parse_anthropic(md, "m")
    assert r["status"] == "restricted" and r["price"] == "from $0.10 / from $0.50"


def test_an_unknown_lifecycle_label_is_not_guessed():
    assert rm.parse_anthropic(ANTHROPIC_MD.replace("Latest", "Sunsetting"), "x") is None


def test_fetch_follows_links_and_reports_unreadable_pages():
    def get(url):
        if "mythos-5-2" in url:
            raise OSError("down")
        return ANTHROPIC_MD
    rows, problems = rm.fetch_anthropic(get)
    assert {r["id"] for r in rows} == {"claude-fable-5-2"} and any("mythos-5-2" in p for p in problems)


def test_merge_replaces_known_ids_and_keeps_unreachable_rows():
    old = [{"vendor": "Anthropic", "id": "a", "v": 1}, {"vendor": "Anthropic", "id": "gone", "v": 1}, {"vendor": "Google", "id": "g"}]
    out = rm.merge_anthropic(old, [{"vendor": "Anthropic", "id": "a", "v": 2}, {"vendor": "Anthropic", "id": "new", "v": 1}])
    assert [(m["id"], m.get("v")) for m in out] == [("a", 2), ("gone", 1), ("g", None), ("new", 1)]


def test_watch_ignores_assets_old_generations_and_known_ids_but_flags_new_flagships():
    page = "gpt-6-astra gpt-6.1-sol gpt-7-nova gpt-6-cyber.png gpt-realtime-2 gpt-5.6-cyber gpt-3-babbage gpt-6-astra-texture.webp"
    known = [{"id": "gpt-6-astra"}, {"id": "gpt-6.1-sol"}]
    unrev, problems = rm.watch(known, get=lambda url: page if "openai" in url else "gemini-4-argon")
    assert unrev["OpenAI"] == ["gpt-5.6-cyber", "gpt-7-nova"] and not problems


def test_an_unreadable_vendor_page_is_a_problem_not_a_clean_bill():
    unrev, problems = rm.watch([], get=lambda url: "<html>no models here</html>")
    assert not unrev and len(problems) == 2


def test_models_page_is_generated_and_in_the_sitemap():
    from eval_agents.site import generated_files
    data = json.loads((ROOT / "docs" / "data" / "results.json").read_text())
    files = {p.name: t for p, t in generated_files(ROOT, data)}
    assert "models.html" in files and "/models</loc>" in files["sitemap.xml"]
    assert files["models.html"].count('href="/models"') == 1  # one nav link, not two


def test_unreviewed_ids_are_shown_not_hidden():
    out = mp.models_section({**GOOD, "unreviewed": {"OpenAI": ["gpt-7-nova"]}}, {"status": "pending"})
    assert "not yet reviewed here: gpt-7-nova" in out


CLAIM = {"vendor": "V", "models": ["A", "B", "C"], "model_ids": {"A": "id-a", "B": "id-b"},
         "rows": [{"benchmark": f"b{i}", "scores": sc} for i, sc in enumerate(
             [{"A": "50%", "B": "40%"}, {"A": "30%", "B": "40%"}, {"A": "9%", "B": "7%"}, {"A": "1%"}])]}
PUB = {"status": "published", "suites": {"public": {"n_tasks": 40, "candidates": {
    "x": {"model": "id-a", "quality_mean": 4.0, "composite": 0.5}, "y": {"model": "id-b", "quality_mean": 3.0, "composite": 0.9},
    "z": {"model": "id-c", "quality_mean": 3.5, "composite": 0.6}}}}}


def test_head_to_head_counts_only_benchmarks_both_models_report():
    assert mp.head_to_head(CLAIM, "A", "B") == (2, 1, 0)


def test_combined_table_sets_each_public_leader_beside_our_two_leaders():
    out = mp.combined_section({"claims": [CLAIM]}, PUB)
    assert "A vs B" in out and "A 2–1" in out          # public tally: A ahead on 2 of 3
    assert "4.00 vs 3.00" in out and "0.90 vs 0.50" in out  # our quality, our composite
    assert "matches our better-replies leader in 1 of 1 pairs and our composite leader in 0 of 1" in out
    assert "id-c appears in none" in out


def test_combined_flags_tables_that_are_not_at_our_effort():
    pub = copy.deepcopy(PUB)
    for c in pub["suites"]["public"]["candidates"].values():
        c["effort"] = "low"
    out = mp.combined_section({"claims": [{**CLAIM, "kind": "independent", "title": "X, high effort", "effort": "high"}]}, pub)
    assert "not our effort" in out


def test_combined_shows_nothing_before_results_are_published_or_with_too_few_shared_benchmarks():
    assert mp.combined_section({"claims": [CLAIM]}, {"status": "pending"}) == ""
    thin = {**CLAIM, "rows": CLAIM["rows"][:2]}
    assert mp.combined_section({"claims": [thin]}, PUB) == ""


def test_model_ids_must_name_models_in_the_table():
    bad = copy.deepcopy(GOOD)
    bad["claims"][0]["model_ids"] = {"Nope": "x"}
    with pytest.raises(mp.ModelsDataError, match="model_ids"):
        mp.validate(bad)


def _variant(slug, name, suffix, ii, scores=None):
    return {"id": "0121d27b-5b8a-4901-8684-80589cc6d40d", "release": {"slug": slug, "name": name}, "name": f"{name} ({suffix})",
            "suffix": suffix, "intelligenceIndex": ii, "scores": scores or {}}


def _aa_page(*variants, stubs=()):
    """The page embeds its JSON escaped inside a string; the per-release stubs carry only slug and name."""
    stub = "".join(f'{{"slug":"{s}","name":"{s}"}},' for s in stubs)
    return (stub + ",".join(json.dumps(v, separators=(",", ":")) for v in variants)).replace('"', '\\"')


def test_artificial_analysis_parser_reads_variants_and_ignores_bare_stubs():
    page = _aa_page(
        _variant("m", "M", "Max, Default Fallback", 59.1, {"automationbench-aa": 0.5}),
        _variant("m", "M", "Low", 34.7),
        _variant("m", "M", "Low", 34.7, {"aa-briefcase": 1200.4}),  # duplicate: the fuller one wins
        stubs=("m", "n"))
    rows = rm.parse_artificial_analysis(page)
    assert set(rows) == {"m:max", "m:low"}  # stubs carry no data and make no rows
    assert rows["m:max"]["intelligenceIndex"] == 59.1 and rows["m:low"]["scores"] == {"aa-briefcase": 1200.4}


def test_artificial_analysis_tiers_use_the_named_variant_and_leave_gaps_not_guesses(monkeypatch):
    page = _aa_page(
        _variant("m", "M", "Low", 40.0, {"automationbench-aa": 0.5, "aa-briefcase": 1200.4}),
        _variant("m", "M", "Max", 50.0, {"automationbench-aa": 0.7}),
        _variant("n", "N", "Low", 45.0, {"automationbench-aa": 0.6}),
        _variant("n", "N", "High", None),  # no index: not usable
        _variant("o", "O", "High", 30.0))
    rows = rm.parse_artificial_analysis(page)
    monkeypatch.setattr(rm, "AA_NOTES", {"N": "N note"})
    monkeypatch.setattr(rm, "AA_MODELS", {"M": ("id-m", "m", {"low": "low", "highest": "max"}),
                                          "N": ("id-n", "n", {"low": "low", "high": "high", "highest": "max"}),
                                          "O": ("id-o", "o", {"low": "low", "high": "high"})})
    claims = rm.aa_claims(rows, date(2026, 11, 10))
    assert [c["effort"] for c in claims] == ["low"]  # high: only O has an index; highest: only M has one
    (claim,) = claims
    assert claim["kind"] == "independent" and claim["models"] == ["M", "N"]
    assert claim["model_ids"] == {"M": "id-m", "N": "id-n"} and "N note" in claim["caveats"]
    assert {r["benchmark"] for r in claim["rows"]} == {"Intelligence Index", "AutomationBench-AA"}  # a row needs 2 models
    assert any("M (Low)" in c for c in claim["caveats"])  # the exact variant is named


def test_default_models_cover_astra_6_3_and_carbon_with_effort_labels_and_notes():
    assert {"Opus 5.5", "GPT-6.3 Astra", "Gemini 4 Carbon"} <= set(rm.AA_MODELS) and "GPT-6 Astra" not in rm.AA_MODELS
    assert rm.AA_MODELS["GPT-6.3 Astra"][1] == "gpt-6-3-astra"
    assert set(rm.AA_NOTES) <= set(rm.AA_MODELS)
    page = _aa_page(*(_variant(slug, col, eff.title(), 40.0 + i, {"automationbench-aa": 0.5})
                      for i, (col, (_, slug, effs)) in enumerate(rm.AA_MODELS.items()) for eff in set(effs.values())))
    claims = rm.aa_claims(rm.parse_artificial_analysis(page), date(2026, 12, 16))
    assert [c["effort"] for c in claims] == ["low", "high", "highest"]
    assert all("Gemini 4 Argon" in c["models"] for c in claims[1:]) and "Gemini 4 Argon" not in claims[0]["models"]


def test_refresh_reports_a_problem_when_artificial_analysis_has_only_stubs():
    models_json = json.loads((ROOT / "docs" / "data" / "models.json").read_text())
    stubs = '{"slug":"claude-opus-5-5","name":"Claude Opus 5.5"}'.replace('"', '\\"')
    out, report = rm.refresh(models_json, date(2026, 12, 16), get=lambda url: stubs if url == rm.AA_URL else "")
    assert "artificial analysis: no readable rows for our models" in report["problems"]
    assert [c for c in out["claims"] if c.get("kind") == "independent"] == [c for c in models_json["claims"] if c.get("kind") == "independent"]


WORKFLOW = ROOT / ".github" / "workflows" / "refresh-models.yml"


def test_refresh_workflow_cannot_mask_exit_3_and_fails_only_at_the_end():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["refresh"]["steps"]
    by_id = {s["id"]: s for s in steps if "id" in s}
    for sid in ("models", "evidence"):
        s = by_id[sid]
        assert "| tee" in s["run"] and s["shell"] == "bash"  # explicit bash = -eo pipefail, so tee cannot swallow exit 3
        assert s["continue-on-error"] is True  # the commit step still runs with the good data
    names = [s.get("name", "") for s in steps]
    assert names.index("Commit and deploy if changed") < names.index("Fail the job if a source could not be read") == len(steps) - 1
    last = steps[-1]
    assert "always()" in last["if"] and "steps.models.outcome" in last["if"] and "steps.evidence.outcome" in last["if"]
    assert "GITHUB_STEP_SUMMARY" in last["run"] and last["run"].rstrip().endswith("exit 1")
    commit = next(s for s in steps if s.get("name") == "Commit and deploy if changed")
    assert "if" not in commit  # default success() is enough because the refresh steps are continue-on-error


def test_not_included_sources_are_listed_with_their_reason():
    out = mp.claims_section({**GOOD, "not_included": [{"name": "Vendor X post", "reason": "page blocks fetches", "source": "https://x.test/p"}]})
    assert "Not included: Vendor X post" in out and "page blocks fetches" in out


def test_a_pair_listed_in_opposite_orders_by_two_sources_is_one_row_with_matching_counts():
    flipped = {**CLAIM, "title": "T2", "models": ["B", "A"], "model_ids": {"B": "id-b", "A": "id-a"}}
    out = mp.combined_section({"claims": [CLAIM, flipped]}, PUB)
    assert out.count("A vs B") + out.count("B vs A") == 1
    assert out.count("A 2–1") == 2  # both sources agree A leads 2 of 3 once the orientation is normalised


def test_deprecated_model_is_noted_beside_its_published_result():
    import json
    import pathlib

    from eval_agents.models_page import ModelsDataError, deprecated_models, validate
    from eval_agents.site import generated_files

    root = pathlib.Path(__file__).resolve().parent.parent
    m = json.loads((root / "docs" / "data" / "models.json").read_text())
    assert deprecated_models(m)["gemini-4-argon"]["successor"] == "gemini-4-carbon"
    bad = json.loads(json.dumps(m))
    next(e for e in bad["models"] if e["id"] == "gemini-4-argon")["deprecated"] = {"since": "2026-12-15"}
    try:
        validate(bad)
        raise AssertionError("a deprecation without a successor must be refused")
    except ModelsDataError:
        pass
    data = json.loads((root / "docs" / "data" / "results.json").read_text())
    rendered = {p.name: t for p, t in generated_files(root, data)}
    assert "gemini-4-argon was deprecated by its vendor on 2026-12-15" in rendered["index.html"]
    assert "has since been deprecated" in rendered["index.html"]
