"""The Models page: sourced rows only, vendor claims kept apart from measured results, refresh parsers."""
import copy
import json
import pathlib

import pytest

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


AA_PAGE = ('{"slug":"m-low","name":"M (Low)","intelligenceIndex":40.0,"scores":{"automationbench-aa":0.5,"aa-briefcase":1200.4}},'
           '{"slug":"m-low","name":"M (Low)"},{"slug":"n-low","name":"N (Low)","intelligenceIndex":45.0,"scores":{"automationbench-aa":0.6}}')


def test_artificial_analysis_parser_keeps_the_fuller_duplicate_and_tiers_leave_gaps_not_guesses(monkeypatch):
    from datetime import date
    page = AA_PAGE.replace('"', '\\"')  # the page embeds its JSON escaped inside a string
    rows = rm.parse_artificial_analysis(page)
    assert rows["m-low"]["intelligenceIndex"] == 40.0
    monkeypatch.setattr(rm, "AA_MODELS", {"M": ("id-m", {"low": "m-low"}), "N": ("id-n", {"low": "n-low"}), "O": ("id-o", {"low": "o-low"})})
    (claim,) = rm.aa_claims(rows, date(2026, 11, 10))
    assert claim["kind"] == "independent" and claim["models"] == ["M", "N"] and claim["effort"] == "low"
    assert {r["benchmark"] for r in claim["rows"]} == {"Intelligence Index", "AutomationBench-AA"}  # a row needs 2 models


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
