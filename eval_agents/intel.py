"""The Intelligence page: what independent evaluators' numbers say, boiled down to a choice per job.

Input is docs/data/evidence.json (see evidence.py): scores other people measured, a price per model, and where each came
from. Output is docs/intel.html, wholly generated in the front page's design.

Method, stated on the page and kept deliberately plain:
- Scores are never averaged. Benchmarks use different scales, so each one only ranks the models on it.
- A job's ranking is the mean of a model's rank across that job's benchmarks, over models that cover enough of them.
  A benchmark where nobody in the field has a score is not used. Every model's score is its best reported setting, which is
  also its most expensive: list price per token therefore understates what the top setting costs.
- A leader whose mean rank is within half a place of the runner-up is called a close call, not a winner.
- The value pick is the best-ranked model whose output price is at most 40% of the leader's and whose mean rank is within
  three places of it; if none is that close, there is no value pick.
- Outside evidence is set beside our own run, and where the two disagree both are shown.
"""
from __future__ import annotations

import html
import json
import math
import pathlib

from .evidence import JOBS
from .models_page import shell

esc = html.escape
TITLE = "Model Intelligence: which model for which job | The Model Ledger"
DESCRIPTION = ("A curated read of independent benchmark results for current Claude, GPT, Gemini and other models, "
               "reduced to a pick per job with price, caveats and where our own tests agree or differ.")
VALUE_RATIO = 0.4
VALUE_MAX_GAP = 3.0  # a cheaper model only counts as a pick if it ranks within this many places of the leader
CLOSE = 0.5
COVERAGE = 0.6
SHOW = 8


def load(path) -> dict:
    path = pathlib.Path(path)
    return json.loads(path.read_text()) if path.exists() else {}


def _rank(scores: dict[str, float]) -> dict[str, int]:
    """Competition ranking, higher is better; equal scores share a rank."""
    return {m: 1 + sum(1 for v in scores.values() if v > s) for m, s in scores.items()}


def job_view(ev: dict, job_id: str) -> dict | None:
    """Ranking for one job, or None when no benchmark of it has scores in the field."""
    benches = [b for b in JOBS[job_id]["benchmarks"] if ev["scores"].get(b)]
    if not benches:
        return None
    need = max(1, math.ceil(COVERAGE * len(benches)))
    covered = {m: [b for b in benches if m in ev["scores"][b]] for m in ev["models"]}
    qualified = [m for m, bs in covered.items() if len(bs) >= need]
    if not qualified:
        return None
    ranks = {b: _rank({m: ev["scores"][b][m]["score"] for m in qualified if m in ev["scores"][b]}) for b in benches}
    rows = []
    for m in qualified:
        mine = [b for b in benches if m in ranks[b]]
        rows.append({"model": m, "mean_rank": sum(ranks[b][m] for b in mine) / len(mine), "n": len(mine),
                     "leads": sum(1 for b in mine if ranks[b][m] == 1), "ranks": {b: ranks[b][m] for b in mine},
                     "price": ev["models"][m].get("price")})
    rows.sort(key=lambda r: (r["mean_rank"], -r["leads"], r["model"]))
    leader = rows[0]
    close = [r["model"] for r in rows[1:] if r["mean_rank"] - leader["mean_rank"] < CLOSE]
    value = None
    if leader["price"]:
        cap = VALUE_RATIO * leader["price"]["out"]
        cheap = [r for r in rows[1:] if r["price"] and r["price"]["out"] <= cap]
        value = cheap[0] if cheap and cheap[0]["mean_rank"] - leader["mean_rank"] <= VALUE_MAX_GAP else None
    split = [{"benchmark": b, "winner": next(m for m, k in ranks[b].items() if k == 1)} for b in benches]
    split = [s for s in split if s["winner"] != leader["model"]]
    return {"id": job_id, "benchmarks": benches, "rows": rows, "leader": leader, "close": close, "value": value,
            "split": split, "thin": len(benches) < 3}


def money(p: dict | None) -> str:
    return "n/a" if not p else f"${p['in']:g} / ${p['out']:g}"


def fmt(x: float) -> str:
    return f"{x:.0f}" if abs(x) >= 100 else f"{x:.3g}"


def brief(view: dict) -> str:
    j, lead = JOBS[view["id"]], view["leader"]
    text = (f'<strong>{esc(j["title"])}:</strong> <code>{esc(lead["model"])}</code> leads: first on {lead["leads"]} of the '
            f'{lead["n"]} benchmarks it has a score on ({len(view["benchmarks"])} in this job)')
    if view["close"]:
        text += f' (a close call with <code>{esc("</code>, <code>".join(view["close"][:2]))}</code>)'
    if view["value"]:
        v = view["value"]
        text += (f'. Best value: <code>{esc(v["model"])}</code> at ${v["price"]["out"]:g} per million output tokens '
                 f'({lead["price"]["out"] / v["price"]["out"]:.0f}x cheaper), ranked {view["rows"].index(v) + 1} of {len(view["rows"])}')
    elif not lead["price"]:
        text += ". No public price for the leader, so no value pick"
    else:
        text += ". No model at under 40% of its price ranks close to it"
    if view["thin"]:
        text += ". Only a few benchmarks back this, so treat it as a lead, not a verdict"
    return text + "."


def job_section(ev: dict, view: dict) -> str:
    j = JOBS[view["id"]]
    rows = view["rows"][:SHOW]
    heads = "".join(f"<th>{esc(b)}</th>" for b in view["benchmarks"])
    body = []
    for r in rows:
        cells = []
        for b in view["benchmarks"]:
            s = ev["scores"][b].get(r["model"])
            k = r["ranks"].get(b)
            cells.append(f'<td>{fmt(s["score"])}<br><span class="mnote">#{k}{" · " + esc(s["effort"] if s["effort"] != "unknown" else "setting not stated") if s["effort"] else ""}</span></td>'
                         if s and k else '<td><span class="mnote">no score</span></td>')
        body.append(f'<tr><th scope="row"><code>{esc(r["model"])}</code></th><td>{r["mean_rank"]:.1f}'
                    f'<br><span class="mnote">{r["n"]} of {len(view["benchmarks"])} scored</span></td><td>{esc(money(r["price"]))}</td>{"".join(cells)}</tr>')
    split = ""
    if view["split"]:
        items = "; ".join(f'{esc(s["benchmark"])}: <code>{esc(s["winner"])}</code>' for s in view["split"])
        split = f'<p class="mnote">Not led by the overall leader: {items}.</p>'
    return (f'<div class="claim"><h3>{esc(j["title"])}</h3><p class="dek">{esc(j["for"])}</p>'
            f'<div class="topic-table reveal"><table><thead><tr><th>Model</th><th>Mean rank</th><th>$/M in / out</th>{heads}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>{split}</div>')


def ours_section(ev: dict, views: list[dict], data: dict) -> str:
    if data.get("status") != "published":
        return ""
    suite = data["suites"][next(iter(data["suites"]))]
    cands = list(suite["candidates"].values())
    pos = {v["id"]: {r["model"]: i + 1 for i, r in enumerate(v["rows"])} for v in views}
    by_comp = sorted(cands, key=lambda c: -c["composite"])
    by_q = sorted(cands, key=lambda c: -c["quality_mean"])
    body = []
    for c in by_comp:
        m = c["model"]
        cells = "".join(f'<td>{pos[v["id"]].get(m, "n/a")}<span class="mnote"> of {len(v["rows"])}</span></td>' for v in views)
        body.append(f'<tr><th scope="row"><code>{esc(m)}</code></th>{cells}<td>{by_comp.index(c) + 1}</td><td>{by_q.index(c) + 1}</td></tr>')
    heads = "".join(f'<th>{esc(JOBS[v["id"]]["title"])}</th>' for v in views)
    head = ('<div class="sec-head reveal"><p class="eyebrow">Beside our own run</p>'
            '<h2>Where outside evidence and our tickets agree, and where they do not</h2>'
            '<p class="dek">Independent benchmarks measure capability on public tasks. Our run measures one workload, support-ticket '
            f'triage, with a gate on policy violations ({suite["n_tasks"]} tickets, reasoning effort '
            f'{esc(next((c.get("effort") for c in cands if c.get("effort")), "") or "unstated")}). They answer different questions, '
            'so a difference is information, not a contradiction. Position is among the current-generation models in each job table; '
            'with only three models tested, our columns are a small sample.</p></div>')
    table = (f'<div class="topic-table reveal"><table><thead><tr><th>Tested here</th>{heads}'
             f'<th>Our composite</th><th>Our reply quality</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>')
    return head + table


def eci_section(ev: dict) -> str:
    if not ev.get("eci"):
        return ""
    body = "".join(f'<tr><th scope="row">{esc(x["name"])}</th><td>{esc(x["org"])}</td><td>{x["eci"]:.0f}'
                   f'<span class="mnote"> ({x["low"]:.0f} to {x["high"]:.0f})</span></td><td>{esc(x["date"])}</td></tr>' for x in ev["eci"])
    return ('<div class="sec-head reveal"><p class="eyebrow">Epoch\'s own index</p><h2>One number, from Epoch</h2>'
            '<p class="dek">Epoch AI combines many benchmarks into its Epoch Capabilities Index. It is their method and their number, '
            'shown here as theirs and not mixed with anything above. The range is Epoch\'s own confidence interval; models whose '
            'ranges overlap are not clearly ordered.</p></div>'
            '<div class="topic-table reveal"><table><thead><tr><th>Model</th><th>Lab</th><th>Index</th><th>Released</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def method_section(ev: dict) -> str:
    s = ev["sources"]
    return ('<div class="sec-head reveal"><p class="eyebrow">Method and sources</p><h2>How this was put together</h2></div>'
            '<ul class="caveats reveal">'
            f'<li>Benchmark scores come from <a href="{esc(s["epoch"]["url"])}">Epoch AI</a>\'s published data '
            f'(<a href="{esc(s["epoch"]["license_url"])}">{esc(s["epoch"]["license"])}</a>), read on {esc(ev["fetched"])}. '
            f'List prices come from the <a href="{esc(s["openrouter"]["url"])}">OpenRouter</a> public catalogue; a lab\'s own price '
            'page is the authority and the <a href="/models">Models page</a> links to it.</li>'
            f'<li>Only models released on or after {esc(ev["field_since"])} are compared. Each score is a model\'s best reported '
            'setting, shown with that setting; higher settings use more tokens, so the list price understates the cost of the top score.</li>'
            '<li>Scores are not averaged across benchmarks. Each benchmark ranks the models on it, and a job\'s ranking is the mean rank '
            f'over the benchmarks a model covers (it must cover at least {int(COVERAGE * 100)}% of them). A gap under half a rank is a close call.</li>'
            f'<li>The value pick is the best-ranked model priced at {int(VALUE_RATIO * 100)}% or less of the leader\'s output price, and only if '
            f'it ranks within {VALUE_MAX_GAP:g} places of the leader. A model scored on fewer benchmarks has a less certain rank, which is why '
            'the table shows how many each was scored on.</li>'
            '<li>Benchmarks were chosen by hand for what each job needs and are listed in <code>eval_agents/evidence.py</code>; '
            'one that no current model has a score on is skipped, not guessed.</li>'
            '<li>These are public capability benchmarks. None of them tests whether a model follows your policy, resists a '
            'prompt-injected request, or keeps its words consistent with the actions it takes. That is the gap our own tests fill.</li></ul>')


def render_page(index_html: str, ev: dict, data: dict, base: str) -> str:
    views = [v for jid in JOBS if (v := job_view(ev, jid))]
    intro = ('<section class="wrap page-top"><div class="sec-head"><p class="eyebrow">Intelligence</p>'
             '<h1>Which model for which job</h1>'
             '<p class="dek">What independent evaluators measured, reduced to a pick per job, with price, the benchmarks that '
             'disagree, and where our own run supports or differs from it. Nothing is averaged across benchmarks, and every '
             'number links back to its source.</p></div>'
             f'<ul class="caveats">{"".join(f"<li>{brief(v)}</li>" for v in views)}</ul></section>')
    jobs = ('<div class="sec-head reveal"><p class="eyebrow">The evidence</p><h2>Top models per job</h2>'
            '<p class="dek">Rank is among the current-generation models with enough coverage. Each cell shows the score, then the '
            'model\'s rank on that benchmark and the setting that produced it.</p></div>' + "".join(job_section(ev, v) for v in views))
    sections = [jobs, ours_section(ev, views, data), eci_section(ev), method_section(ev)]
    return shell(index_html, title=TITLE, description=DESCRIPTION, path="/intel", intro=intro, sections=sections, base=base)
