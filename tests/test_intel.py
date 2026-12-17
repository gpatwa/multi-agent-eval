import io
import json
import pathlib
import zipfile
from datetime import date

from eval_agents import evidence as ev
from eval_agents import intel
from eval_agents.models_page import shell

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_family_and_effort():
    assert ev.family_and_effort("gpt-6.3-astra_max") == ("gpt-6.3-astra", "max")
    assert ev.family_and_effort("claude-fable-5") == ("claude-fable-5", "")


def test_parse_scores_keeps_best_setting_and_skips_junk():
    text = ("Model version,Score,Release date,Organization\n"
            "m-a_low,0.5,2026-10-01,Lab\nm-a_high,0.7,2026-10-01,Lab\nm-b_high,,2026-10-01,Lab\n"
            "m-c-fallback_max,0.9,2026-10-01,Lab\nm-d_max,n/a,2026-10-01,Lab\n")
    got = ev.parse_scores(text, "Score")
    assert set(got) == {"m-a"} and got["m-a"]["score"] == 0.7 and got["m-a"]["effort"] == "high"


def test_parse_openrouter_normalises_names_and_skips_variants():
    payload = {"data": [
        {"id": "anthropic/claude-fable-5.2", "pricing": {"prompt": "0.000008", "completion": "0.00004"}},
        {"id": "anthropic/claude-fable-5.2:batch", "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
        {"id": "~google/gemini-carbon-latest", "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
        {"id": "x/free", "pricing": {"prompt": "bad", "completion": "0"}}]}
    got = ev.parse_openrouter(payload)
    assert list(got) == ["claudefable52"] and got["claudefable52"]["out"] == 40.0
    assert ev.norm("claude-fable-5-2") == "claudefable52"


def _fake_zip(models: dict[str, dict[str, float]]) -> bytes:
    """models: family -> {csv file: score}; a tiny Epoch-shaped bundle covering every curated benchmark."""
    files: dict[str, list[str]] = {}
    for job in ev.JOBS.values():
        for _, (fname, col) in job["benchmarks"].items():
            files.setdefault(fname, [f"Model version,{col},Release date,Organization"])
    for fam, per in models.items():
        for fname, lines in files.items():
            if fname in per:
                lines.append(f"{fam}_max,{per[fname]},2026-10-10,Lab")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for fname, lines in files.items():
            z.writestr(fname, "\n".join(lines) + "\n")
        z.writestr("epoch_capabilities_index/eci_scores.csv",
                   "Model,Display name,eci,eci_ci_low,eci_ci_high,date,Organization\nA,A,150,148,152,2026-11-01,Lab\n"
                   "Old,Old,100,99,101,2025-01-01,Lab\n")
    return buf.getvalue()


def _evidence(strengths: dict[str, float]) -> dict:
    allfiles = [f for j in ev.JOBS.values() for f, _ in j["benchmarks"].values()]
    models = {m: {f: s for f in allfiles} for m, s in strengths.items()}
    prices = {"data": [{"id": f"lab/{m}", "pricing": {"prompt": str(p[0] / 1e6), "completion": str(p[1] / 1e6)}}
                       for m, p in {"big": (10, 50), "mid": (2, 10), "tiny": (0.1, 0.5), "rival": (9, 45)}.items()]}
    return ev.build(_fake_zip(models), prices, date(2026, 12, 16))


def test_build_field_prices_and_eci():
    e = _evidence({"big": 0.9, "mid": 0.8, "tiny": 0.2})
    assert set(e["models"]) == {"big", "mid", "tiny"}
    assert e["models"]["big"]["price"]["out"] == 50.0
    assert [x["name"] for x in e["eci"]] == ["A"]  # the pre-field model is dropped
    assert e["missing_benchmarks"] == [] and e["fetched"] == "2026-12-16"


def test_job_view_leader_value_close_and_thin():
    e = _evidence({"big": 0.9, "mid": 0.8, "tiny": 0.2, "rival": 0.89})
    v = intel.job_view(e, "software")
    assert v["leader"]["model"] == "big" and v["leader"]["leads"] == len(v["benchmarks"])
    assert v["close"] == []  # rival is a full place behind on every benchmark
    assert v["value"]["model"] == "mid"  # 5x cheaper and only two places behind; tiny is cheaper still but ranks too far back
    assert intel.job_view(e, "knowledge")["thin"] is True


def test_value_pick_withheld_when_cheaper_models_rank_far_behind():
    e = _evidence({"big": 0.9, "a": 0.85, "b": 0.84, "c": 0.83, "mid": 0.8})
    e["models"]["big"]["price"] = {"in": 10, "out": 50, "openrouter_id": "x"}
    e["models"]["mid"]["price"] = {"in": 1, "out": 5, "openrouter_id": "y"}
    for m in ("a", "b", "c"):
        e["models"][m]["price"] = {"in": 9, "out": 45, "openrouter_id": m}
    v = intel.job_view(e, "software")
    assert v["value"] is None  # mid is cheap but four places behind, beyond VALUE_MAX_GAP


def test_split_lists_benchmarks_the_leader_does_not_win():
    e = _evidence({"big": 0.9, "mid": 0.8})
    e["scores"]["MirrorCode"]["mid"]["score"] = 0.95
    v = intel.job_view(e, "software")
    assert {"benchmark": "MirrorCode", "winner": "mid"} in v["split"]


def test_render_page_is_self_contained_and_marks_nav():
    index = (ROOT / "docs" / "index.html").read_text()
    e = _evidence({"big": 0.9, "mid": 0.8, "tiny": 0.2})
    page = intel.render_page(index, e, {"status": "pending"}, "https://example.test")
    assert 'href="/intel" aria-current="page"' in page and '<link rel="canonical" href="https://example.test/intel">' in page
    assert "Epoch AI" in page and "CC BY 4.0" in page and "Beside our own run" not in page  # no published run, no comparison


def test_committed_evidence_file_matches_what_the_code_expects():
    e = json.loads((ROOT / "docs" / "data" / "evidence.json").read_text())
    assert e["schema"] == ev.SCHEMA and set(e["scores"]) == {b for j in ev.JOBS.values() for b in j["benchmarks"]}
    assert all(m in e["models"] for per in e["scores"].values() for m in per)
    assert "Epoch" in json.dumps(e["sources"])


def test_shell_marks_only_its_own_path():
    index = (ROOT / "docs" / "index.html").read_text()
    page = shell(index, title="t", description="d", path="/models", intro="", sections=[], base="")
    assert 'href="/models" aria-current="page"' in page and 'href="/intel" aria-current' not in page


def test_page_is_visual_and_interactive_but_complete_without_javascript():
    index = (ROOT / "docs" / "index.html").read_text()
    e = _evidence({"big": 0.9, "mid": 0.8, "tiny": 0.2, "rival": 0.7})
    page = intel.render_page(index, e, {"status": "pending"}, "")
    assert page.count('role="tabpanel"') == 4  # every job is in the HTML, so the page works with scripts off
    assert 'id="budget"' in page and 'class="tabs"' in page and "data-lab=" in page
    assert page.count("<svg") >= 5 and 'data-out="50"' in page  # value maps, and prices ride on the rows for the budget filter
    assert page.count("<tr") > 8 and "<details" in page  # method text sits behind a disclosure, not in the way


def test_heat_cells_carry_the_score_in_a_tooltip_not_in_the_cell():
    index = (ROOT / "docs" / "index.html").read_text()
    e = _evidence({"big": 0.9, "mid": 0.8})
    page = intel.render_page(index, e, {"status": "pending"}, "")
    assert "big · FrontierSWE: 0.9 · rank 1 of 2 · max" in page
