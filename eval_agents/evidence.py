"""Collect what independent evaluators publish about current models, into one small snapshot: docs/data/evidence.json.

Sources, both public and machine-readable:
- Epoch AI's benchmark bundle (https://epoch.ai/data/benchmark_data.zip, CC BY 4.0): one CSV per benchmark, each row a
  model at one reasoning-effort setting, plus Epoch's own capabilities index.
- OpenRouter's public model catalogue: list prices, so a pick can be weighed against what it costs.

What is kept is decided here, not by the data: JOBS names the benchmarks worth reading for each job a team hires a model
for, and the score column of each. A benchmark that is not listed is not used. Nothing is averaged across benchmarks and
nothing is invented: a model without a score on a benchmark simply has none.

Pure parsing is separate from fetching, so the parsers are tested without a network.
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
import zipfile
from datetime import date

SCHEMA = 1
UA = "model-ledger-refresh (+https://github.com/gpatwa/multi-agent-eval)"
EPOCH_URL = "https://epoch.ai/data/benchmark_data.zip"
EPOCH_PAGE = "https://epoch.ai/benchmarks"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
FIELD_SINCE = "2026-09-01"  # the current generation: models released on or after this date
MIN_BENCHMARKS = 8          # a model must have scores on at least this many of the curated benchmarks to be in the field

# job -> (title, what a team is choosing for, {benchmark: (epoch csv file, score column)})
JOBS: dict[str, dict] = {
    "software": {
        "title": "Software engineering",
        "for": "Coding assistants, code review, large refactors, building features from a spec.",
        "benchmarks": {
            "FrontierSWE": ("frontierswe_external.csv", "Score"),
            "FrontierCode": ("frontiercode_external.csv", "Main score"),
            "MirrorCode": ("mirrorcode.csv", "Best score (across scorers)"),
            "CursorBench": ("cursorbench_external.csv", "Score"),
            "WebDev Arena": ("webdev_arena_external.csv", "Arena Score"),
            "SciCode": ("scicode_external.csv", "Score"),
        },
    },
    "agents": {
        "title": "Agents and long-running work",
        "for": "Agents that carry out multi-step tasks on their own: operations, back-office work, research assistants.",
        "benchmarks": {
            "APEX-Agents": ("apex_agents_external.csv", "Pass@1 score"),
            "Vending-Bench 2": ("vending_bench_2_external.csv", "Score"),
            "GDP.pdf": ("gdp_pdf_external.csv", "GDP.pdf score"),
            "WeirdML v3": ("weirdml_v3_external.csv", "Max performance"),
            "MazeBench": ("mazebench_external.csv", "Score"),
        },
    },
    "reasoning": {
        "title": "Reasoning, maths and science",
        "for": "Analysis that has to be right: quantitative work, technical Q&A, problems with no lookup.",
        "benchmarks": {
            "GPQA Diamond": ("gpqa_diamond.csv", "Best score (across scorers)"),
            "FrontierMath Tiers 1-3": ("frontiermath_tiers_1_3_v2.csv", "Best score (across scorers)"),
            "FrontierMath Tier 4": ("frontiermath_tier_4_v2.csv", "Best score (across scorers)"),
            "OTIS Mock AIME": ("otis_mock_aime_2024_2025.csv", "Best score (across scorers)"),
            "ProofBench": ("proofbench_external.csv", "Accuracy"),
            "CritPt v2": ("critpt_v2_external.csv", "Accuracy"),
            "ARC-AGI-2": ("arc_agi_2_external.csv", "Score"),
            "SimpleBench": ("simplebench_external.csv", "Score (AVG@5)"),
            "ALE-Bench": ("ale_bench_external.csv", "Performance"),
        },
    },
    "knowledge": {
        "title": "Factual accuracy",
        "for": "Answering from what the model knows, without a document to lean on.",
        "benchmarks": {"SimpleQA Verified": ("simpleqa_verified.csv", "Best score (across scorers)")},
    },
}


def family_and_effort(model_version: str) -> tuple[str, str]:
    """'gpt-6.3-astra_max' -> ('gpt-6.3-astra', 'max'). A row with no setting suffix has effort ''."""
    fam, _, eff = model_version.partition("_")
    return fam.strip(), eff.strip()


def parse_scores(csv_text: str, column: str) -> dict[str, dict]:
    """family -> {score, effort, released, org}: the best score the family reached across its effort settings and scorers."""
    best: dict[str, dict] = {}
    for r in csv.DictReader(io.StringIO(csv_text)):
        mv = (r.get("Model version") or "").strip()
        raw = (r.get(column) or "").strip()
        if not mv or not raw:
            continue
        try:
            score = float(raw)
        except ValueError:
            continue
        fam, eff = family_and_effort(mv)
        if not fam or "fallback" in fam:
            continue
        cur = best.get(fam)
        if cur is None or score > cur["score"]:
            best[fam] = {"score": score, "effort": eff, "released": (r.get("Release date") or "").strip(),
                         "org": (r.get("Organization") or "").strip()}
    return best


def parse_eci(csv_text: str, since: str = FIELD_SINCE, limit: int = 12) -> list[dict]:
    """Epoch's own capabilities index, newest generation only, highest first. It is Epoch's number, shown as theirs."""
    rows = []
    for r in csv.DictReader(io.StringIO(csv_text)):
        try:
            rows.append({"name": r["Display name"] or r["Model"], "eci": float(r["eci"]), "low": float(r["eci_ci_low"]),
                         "high": float(r["eci_ci_high"]), "date": r["date"], "org": r["Organization"]})
        except (KeyError, ValueError):
            continue
    return sorted((x for x in rows if x["date"] >= since), key=lambda x: -x["eci"])[:limit]


def norm(model_id: str) -> str:
    """One key for the same model across naming styles: 'anthropic/claude-fable-5.2' and 'claude-fable-5-2' agree."""
    return re.sub(r"[^a-z0-9]", "", model_id.split("/")[-1].lower())


def parse_openrouter(payload: dict) -> dict[str, dict]:
    """normalised model key -> {openrouter_id, in, out} in USD per million tokens, from the public catalogue."""
    out: dict[str, dict] = {}
    for x in payload.get("data", []):
        mid = x.get("id", "")
        if mid.endswith(":batch") or ":" in mid or mid.startswith("~"):
            continue
        p = x.get("pricing") or {}
        try:
            cin, cout = float(p["prompt"]) * 1e6, float(p["completion"]) * 1e6
        except (KeyError, ValueError, TypeError):
            continue
        out.setdefault(norm(mid), {"openrouter_id": mid, "in": round(cin, 4), "out": round(cout, 4)})
    return out


def build(zip_bytes: bytes, openrouter: dict, today: date | None = None) -> dict:
    """The evidence snapshot from Epoch's zip and the OpenRouter catalogue. Deterministic given its inputs."""
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = set(z.namelist())
    scores: dict[str, dict[str, dict]] = {}
    missing = []
    for job in JOBS.values():
        for bench, (fname, col) in job["benchmarks"].items():
            if fname not in names:
                missing.append(bench)
                continue
            scores[bench] = parse_scores(z.read(fname).decode("utf-8"), col)
    # The field: current-generation models with enough coverage to compare.
    covered: dict[str, int] = {}
    meta: dict[str, dict] = {}
    for per in scores.values():
        for fam, s in per.items():
            if s["released"] >= FIELD_SINCE:
                covered[fam] = covered.get(fam, 0) + 1
                meta[fam] = {"org": s["org"], "released": s["released"]}
    field = sorted(f for f, n in covered.items() if n >= MIN_BENCHMARKS)
    prices = parse_openrouter(openrouter)
    models = {f: {**meta[f], "benchmarks": covered[f], "price": prices.get(norm(f))} for f in field}
    kept = {b: {f: {"score": s["score"], "effort": s["effort"]} for f, s in per.items() if f in models}
            for b, per in scores.items()}
    eci = parse_eci(z.read("epoch_capabilities_index/eci_scores.csv").decode("utf-8")) \
        if "epoch_capabilities_index/eci_scores.csv" in names else []
    return {
        "schema": SCHEMA, "fetched": (today or date.today()).isoformat(), "field_since": FIELD_SINCE,
        "sources": {
            "epoch": {"name": "Epoch AI", "url": EPOCH_PAGE, "data": EPOCH_URL, "license": "CC BY 4.0",
                      "license_url": "https://creativecommons.org/licenses/by/4.0/"},
            "openrouter": {"name": "OpenRouter", "url": OPENROUTER_URL},
        },
        "models": models, "scores": kept, "missing_benchmarks": sorted(missing), "eci": eci,
    }


def fetch(url: str, timeout: int = 90) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def collect(today: date | None = None) -> dict:
    return build(fetch(EPOCH_URL), json.loads(fetch(OPENROUTER_URL)), today)


def dump(evidence: dict) -> str:
    return json.dumps(evidence, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
