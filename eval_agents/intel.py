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

from .evidence import JOBS, norm
from .models_page import shell

esc = html.escape
TITLE = "Model Intelligence: which model for which job | The Model Ledger"
DESCRIPTION = ("A curated read of independent benchmark results for current Claude, GPT, Gemini and other models, "
               "reduced to a pick per job with price, caveats and where our own tests agree or differ.")
VALUE_RATIO = 0.4
VALUE_MAX_GAP = 3.0  # a cheaper model only counts as a pick if it ranks within this many places of the leader
CLOSE = 0.5
COVERAGE = 0.6
SHOW = 10
BUDGETS = [0.5, 1, 2, 5, 10, 20, 50]  # output $ per million tokens offered by the budget slider; the last step is "any"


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
            "split": split, "thin": len(benches) < 3, "counts": {b: len(ranks[b]) for b in benches}}



LABS = {"Anthropic": "Anthropic", "OpenAI": "OpenAI", "Google DeepMind": "Google"}
LAB_CLASS = {"Anthropic": "la", "OpenAI": "lb", "Google": "lgl", "Other": "lo"}


def lab_of(ev: dict, model: str) -> str:
    return LABS.get(ev["models"][model]["org"], "Other")


def fmt(x: float) -> str:
    return f"{x:.0f}" if abs(x) >= 100 else f"{x:.3g}"


def money(p: dict | None) -> str:
    return "no public price" if not p else f"${p['in']:g} in / ${p['out']:g} out per million tokens"


def tested_models(data: dict) -> dict[str, dict]:
    if data.get("status") != "published":
        return {}
    suite = data["suites"][next(iter(data["suites"]))]
    return {c["model"]: c for c in suite["candidates"].values()}


# ------------------------------------------------------------------ the four picks (top of page)
def pick_card(view: dict) -> str:
    lead, val = view["leader"], view["value"]
    share = 100 * lead["leads"] // max(1, lead["n"])
    value = (f'<span class="pv">Value: <code>{esc(val["model"])}</code> · {lead["price"]["out"] / val["price"]["out"]:.0f}x cheaper</span>'
             if val else '<span class="pv none">No cheaper model comes close</span>')
    close = f'<span class="pc">close call: <code>{esc(view["close"][0])}</code></span>' if view["close"] else ""
    thin = '<span class="pc">only one benchmark</span>' if view["thin"] else ""
    return (f'<a class="pick" href="#explore" data-job="{view["id"]}"><span class="pj">{esc(JOBS[view["id"]]["title"])}</span>'
            f'<span class="pm">{esc(lead["model"])}</span>'
            f'<span class="bar" title="first on {lead["leads"]} of {lead["n"]} benchmarks"><i style="--w:{share}%"></i></span>'
            f'<span class="ps">first on {lead["leads"]} of {lead["n"]}</span>{value}{close}{thin}</a>')


# ------------------------------------------------------------------ heat grid
def heat_grid(ev: dict, view: dict, tested: dict) -> str:
    th = "".join(f'<th class="bh"><span>{esc(b)}</span></th>' for b in view["benchmarks"])
    rows = []
    for i, r in enumerate(view["rows"]):
        m, lab = r["model"], lab_of(ev, r["model"])
        cells = []
        for b in view["benchmarks"]:
            s, k = ev["scores"][b].get(m), r["ranks"].get(b)
            if not (s and k):
                cells.append('<td class="hc none" title="no score published">·</td>')
                continue
            top = view["counts"][b]
            t = 8 + 72 * (1 - (k - 1) / max(1, top - 1))
            setting = s["effort"] if s["effort"] and s["effort"] != "unknown" else "setting not stated"
            tip = f'{m} · {b}: {fmt(s["score"])} · rank {k} of {top} · {setting}'
            cells.append(f'<td class="hc" style="--t:{t:.0f}%" tabindex="0" data-tip="{esc(tip, quote=True)}"><span>{k}</span></td>')
        price = r["price"]
        out = f'{price["out"]:g}' if price else ""
        mark = ' <span class="me" title="tested here">●</span>' if m in tested else ""
        rows.append(f'<tr data-model="{esc(m)}" data-lab="{lab}" data-out="{out}"{" class=extra" if i >= SHOW else ""}>'
                    f'<th scope="row"><code>{esc(m)}</code>{mark}</th><td class="mr">{r["mean_rank"]:.1f}</td>'
                    f'<td class="pr">{("$" + out) if out else "n/a"}</td>{"".join(cells)}</tr>')
    return (f'<div class="heat"><table><thead><tr><th>Model</th><th class="bh"><span>Mean rank</span></th><th class="bh"><span>$ / M out</span></th>{th}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


# ------------------------------------------------------------------ value map (scatter, price vs rank)
def value_map(ev: dict, view: dict, tested: dict) -> str:
    W, H, L, R, T, B = 560, 330, 46, 16, 14, 40
    pts = [r for r in view["rows"] if r["price"]]
    if len(pts) < 2:
        return '<p class="mnote">Not enough public prices to draw a value map.</p>'
    lo, hi = min(r["price"]["out"] for r in pts), max(r["price"]["out"] for r in pts)
    lo, hi = max(lo, 0.05), max(hi, lo * 2)
    top = max(r["mean_rank"] for r in pts)
    x = lambda v: L + (W - L - R) * (math.log10(max(v, lo)) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))  # noqa: E731
    y = lambda k: T + (H - T - B) * (k - 1) / max(1.0, top - 1)  # noqa: E731  (1 = best = top)
    ticks = [v for v in (0.1, 0.5, 1, 2, 5, 10, 20, 50) if lo * 0.9 <= v <= hi * 1.1]
    grid = "".join(f'<line class="gl" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{T}" y2="{H - B}"/><text class="ax" x="{x(v):.1f}" y="{H - B + 16}" text-anchor="middle">${v:g}</text>' for v in ticks)
    yt = "".join(f'<text class="ax" x="{L - 8}" y="{y(k) + 4:.1f}" text-anchor="end">{k}</text>' for k in range(1, int(top) + 1, max(1, int(top) // 5)))
    frontier, best = [], None
    for r in sorted(pts, key=lambda r: (r["price"]["out"], r["mean_rank"])):
        if best is None or r["mean_rank"] < best:
            frontier.append(r)
            best = r["mean_rank"]
    path = ""
    if len(frontier) > 1:
        d = f'M{x(frontier[0]["price"]["out"]):.1f},{y(frontier[0]["mean_rank"]):.1f}'
        for r in frontier[1:]:
            d += f' H{x(r["price"]["out"]):.1f} V{y(r["mean_rank"]):.1f}'
        path = f'<path class="fr" d="{d}"/>'
    lead, val = view["leader"]["model"], (view["value"] or {}).get("model")
    dots = []
    for r in pts:
        m, lab = r["model"], lab_of(ev, r["model"])
        isT = m in tested
        label = ""
        if m in (lead, val) or isT:
            flip = x(r["price"]["out"]) > W * 0.62
            label = (f'<text class="pl" x="{x(r["price"]["out"]) + (-9 if flip else 9):.1f}" y="{y(r["mean_rank"]) + 4:.1f}" '
                     f'text-anchor="{"end" if flip else "start"}">{esc(m)}</text>')
        tip = f'{m} · mean rank {r["mean_rank"]:.1f} · ${r["price"]["out"]:g} per million output tokens'
        dots.append(f'<g class="pt {LAB_CLASS[lab]}{" tested" if isT else ""}" data-model="{esc(m)}" tabindex="0" data-tip="{esc(tip, quote=True)}">'
                    f'<circle cx="{x(r["price"]["out"]):.1f}" cy="{y(r["mean_rank"]):.1f}" r="{7 if m == lead else 5.5}"/>{label}</g>')
    legend = "".join(f'<span class="lg {c}"><i></i>{n}</span>' for n, c in (("Anthropic", "la"), ("OpenAI", "lb"), ("Google", "lgl"), ("Other", "lo")))
    unpriced = sum(1 for r in view["rows"] if not r["price"])
    note = f' · {unpriced} model{"s" if unpriced != 1 else ""} without a public price {"are" if unpriced != 1 else "is"} not drawn.' if unpriced else ""
    return (f'<figure class="vmap"><svg viewBox="0 0 {W} {H}" role="img" aria-label="Price against rank for {esc(JOBS[view["id"]]["title"])}">'
            f'{grid}{yt}<text class="ax" x="{(L + W - R) / 2:.0f}" y="{H - 6}" text-anchor="middle">output price, $ per million tokens (log scale) →</text>'
            f'<text class="ax" transform="translate(12 {(T + H - B) / 2:.0f}) rotate(-90)" text-anchor="middle">← better mean rank</text>{path}{"".join(dots)}</svg>'
            f'<figcaption>{legend}<span class="lg fl"><i></i>best rank for the price</span><span class="lg me">● tested here</span>{note}</figcaption></figure>')


def job_panel(ev: dict, view: dict, tested: dict) -> str:
    j = JOBS[view["id"]]
    split = ""
    if view["split"]:
        split = '<p class="mnote">Led by someone else: ' + ", ".join(f'{esc(s["benchmark"])} → <code>{esc(s["winner"])}</code>' for s in view["split"]) + "</p>"
    return (f'<div class="job" data-job="{view["id"]}" role="tabpanel"><p class="jfor">{esc(j["for"])}</p>'
            f'<div class="best" aria-live="polite"></div><div class="jgrid">{heat_grid(ev, view, tested)}{value_map(ev, view, tested)}</div>{split}</div>')


def explore_section(ev: dict, views: list[dict], tested: dict) -> str:
    tabs = "".join(f'<button type="button" role="tab" data-job="{v["id"]}" aria-selected="{"true" if i == 0 else "false"}">{esc(JOBS[v["id"]]["title"])}</button>' for i, v in enumerate(views))
    labs = "".join(f'<button type="button" class="chip" data-lab="{l}" aria-pressed="{"true" if l == "all" else "false"}">{n}</button>'
                   for l, n in (("all", "All labs"), ("Anthropic", "Anthropic"), ("OpenAI", "OpenAI"), ("Google", "Google"), ("Other", "Others")))
    budget = (f'<label class="budget">Budget <input type="range" id="budget" min="0" max="{len(BUDGETS)}" step="1" value="{len(BUDGETS)}" '
              f'aria-label="Maximum output price per million tokens"><output id="budget-out">any price</output></label>')
    panels = "".join(job_panel(ev, v, tested) for v in views)
    return ('<div id="explore"><div class="sec-head reveal"><p class="eyebrow">Explore</p><h2>Pick a job, set a budget</h2></div>'
            f'<div class="controls js-only"><div class="tabs" role="tablist">{tabs}</div><div class="row2">{labs}{budget}</div></div>'
            f'<div class="panels" data-budgets="{",".join(str(b) for b in BUDGETS)}">{panels}</div>'
            '<p class="legendline">Each cell is the model\'s <strong>rank on that benchmark</strong> (1 is best), darker is better. Hover a cell for the score.</p></div>')


# ------------------------------------------------------------------ our tests vs outside evidence (bump chart)
def bump_section(ev: dict, views: list[dict], data: dict, tested: dict) -> str:
    present = [m for m in tested if all(any(r["model"] == m for r in v["rows"]) for v in views)]
    if len(present) < 2:
        return ""
    SHORT = {"software": "Software", "agents": "Agents", "reasoning": "Reasoning", "knowledge": "Facts"}
    pos_of = {m: [next(k for k, r in enumerate(v["rows"], 1) if r["model"] == m) for v in views] for m in present}
    maxk = max(max(p) for p in pos_of.values())
    W, L, R, T, B = 640, 70, 200, 34, 22
    H = T + B + 22 * max(6, maxk)
    cols = [L + (W - L - R) * i / (len(views) - 1) for i in range(len(views))]
    y = lambda k: T + (H - T - B) * (k - 1) / max(1, maxk - 1)  # noqa: E731
    cands = sorted(tested.values(), key=lambda c: -c["composite"])
    by_q = sorted(tested.values(), key=lambda c: -c["quality_mean"])
    palette = {m: ("var(--chart-a)", "var(--chart-b)", "var(--good)")[i % 3] for i, m in enumerate(sorted(present))}
    heads = "".join(f'<text class="ax" x="{cols[i]:.0f}" y="{T - 14}" text-anchor="middle">{SHORT.get(v["id"], v["id"])}</text>' for i, v in enumerate(views))
    guides = "".join(f'<line class="gl" x1="{c:.0f}" x2="{c:.0f}" y1="{T - 6}" y2="{H - B + 6}"/>' for c in cols)
    ends = {m: y(p[-1]) for m, p in pos_of.items()}  # right-hand labels, nudged apart so they never overlap
    placed, last = {}, -99.0
    for m in sorted(ends, key=ends.get):
        placed[m] = max(ends[m], last + 34)
        last = placed[m]
    lines = []
    for m in present:
        pos = pos_of[m]
        pts = " ".join(f"{cols[i]:.0f},{y(k):.1f}" for i, k in enumerate(pos))
        comp = [c["model"] for c in cands].index(m) + 1
        qual = [c["model"] for c in by_q].index(m) + 1
        dots = "".join(f'<circle cx="{cols[i]:.0f}" cy="{y(k):.1f}" r="9" data-tip="{esc(m, quote=True)} · {esc(JOBS[views[i]["id"]]["title"], quote=True)}: place {k} of {len(views[i]["rows"])}"/>'
                       f'<text class="bn" x="{cols[i]:.0f}" y="{y(k) + 3.5:.1f}" text-anchor="middle">{k}</text>' for i, k in enumerate(pos))
        lines.append(f'<g class="ln" style="--c:{palette[m]}" tabindex="0"><polyline points="{pts}"/>{dots}'
                     f'<text class="ll" x="{cols[-1] + 20:.0f}" y="{placed[m]:.1f}">{esc(m)}</text>'
                     f'<text class="ls" x="{cols[-1] + 20:.0f}" y="{placed[m] + 14:.1f}">our run: #{comp} composite · #{qual} replies</text></g>')
    suite = data["suites"][next(iter(data["suites"]))]
    effort = next((c.get("effort") for c in tested.values() if c.get("effort")), "") or "unstated"
    return ('<div class="sec-head reveal"><p class="eyebrow">Beside our own run</p><h2>Outside rank vs our result</h2></div>'
            f'<figure class="bump reveal"><svg viewBox="0 0 {W} {H}" role="img" aria-label="Rank of each tested model in each job">{heads}{"".join(lines)}</svg>'
            f'<figcaption>Place among the current-generation field (1 is best). Labels on the right are our own result on {suite["n_tasks"]} '
            f'support tickets at {esc(effort)} effort. Hover a line to isolate it. A gap is information: outside benchmarks test capability, we test one workload under a policy gate.</figcaption></figure>')


# ------------------------------------------------------------------ Epoch index (dot plot with ranges)
def eci_section(ev: dict, tested: dict) -> str:
    rows = ev.get("eci") or []
    if not rows:
        return ""
    W, H0, L, R, T = 640, 22, 150, 20, 26
    lo, hi = min(r["low"] for r in rows) - 2, max(r["high"] for r in rows) + 2
    x = lambda v: L + (W - L - R) * (v - lo) / (hi - lo)  # noqa: E731
    H = T + H0 * len(rows) + 22
    tnames = {norm(m) for m in tested}
    ticks = "".join(f'<line class="gl" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{T - 6}" y2="{H - 18}"/><text class="ax" x="{x(v):.1f}" y="{H - 4}" text-anchor="middle">{v}</text>'
                    for v in range(int(lo // 5 * 5) + 5, int(hi) + 1, 5))
    out = []
    for i, r in enumerate(rows):
        cy = T + H0 * i + 8
        mine = norm(r["name"]) in tnames
        tip = f'{r["name"]} · Epoch index {r["eci"]:.0f} (range {r["low"]:.0f} to {r["high"]:.0f}) · released {r["date"]}'
        out.append(f'<g class="ec{" tested" if mine else ""}" tabindex="0" data-tip="{esc(tip, quote=True)}"><text class="el" x="{L - 10}" y="{cy + 4}" text-anchor="end">{esc(r["name"])}</text>'
                   f'<line x1="{x(r["low"]):.1f}" x2="{x(r["high"]):.1f}" y1="{cy}" y2="{cy}"/><circle cx="{x(r["eci"]):.1f}" cy="{cy}" r="5"/></g>')
    return ('<div class="sec-head reveal"><p class="eyebrow">Epoch\'s own index</p><h2>One composite number, from Epoch</h2></div>'
            f'<figure class="eci reveal"><svg viewBox="0 0 {W} {H}" role="img" aria-label="Epoch Capabilities Index with ranges">{ticks}{"".join(out)}</svg>'
            '<figcaption>Epoch\'s method and Epoch\'s number, not ours. Bars are Epoch\'s own ranges; where bars overlap the order is not settled. Ringed = tested here.</figcaption></figure>')


def method_section(ev: dict) -> str:
    s = ev["sources"]
    return ('<details class="method reveal"><summary>How this was put together</summary><ul class="caveats">'
            f'<li>Scores: <a href="{esc(s["epoch"]["url"])}">Epoch AI</a> ({esc(s["epoch"]["license"])}), read {esc(ev["fetched"])}. '
            f'Prices: <a href="{esc(s["openrouter"]["url"])}">OpenRouter</a> list prices; each lab\'s own page is the authority (see <a href="/models">Models</a>).</li>'
            f'<li>Only models released on or after {esc(ev["field_since"])}. Each score is a best reported setting, shown on hover; higher settings use more tokens, so list price understates the cost of the top score.</li>'
            f'<li>No scores are averaged across benchmarks. Each benchmark ranks the models on it; a job\'s rank is the mean over the benchmarks a model covers (at least {int(COVERAGE * 100)}% of them). A gap under half a place is a close call.</li>'
            f'<li>Value pick: best-ranked model at {int(VALUE_RATIO * 100)}% or less of the leader\'s output price, and within {VALUE_MAX_GAP:g} places of it.</li>'
            '<li>Benchmarks are hand-picked per job in <code>eval_agents/evidence.py</code>. None tests policy compliance, prompt-injection resistance or reply-versus-action consistency; our own tests do.</li>'
            '</ul></details>')


CSS = """
  .page-top{padding-bottom:30px;}
  .pick-grid{display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; margin-top:22px;}
  .pick{display:grid; gap:4px; padding:14px 16px; border:1px solid var(--line); border-radius:12px; background:var(--surface-raised); color:var(--ink); text-decoration:none; transition:border-color .15s, transform .15s;}
  .pick:hover,.pick:focus-visible{border-color:var(--brass); transform:translateY(-2px);}
  .pj{font-size:11px; letter-spacing:.07em; text-transform:uppercase; color:var(--slate);}
  .pm{font-family:"Geist Mono",monospace; font-size:15px; font-weight:600; color:var(--brass-strong); overflow-wrap:anywhere;}
  .pick .bar{display:block; height:5px; border-radius:3px; background:var(--line); overflow:hidden; margin:4px 0 2px;} .pick .bar i{display:block; height:100%; width:var(--w); background:var(--brass);}
  .ps,.pv,.pc{font-size:12.5px; color:var(--slate);} .pv code{color:var(--ink);} .pv.none{opacity:.8;} .pc{color:var(--critical);}
  .js-only{display:none;} .js .js-only{display:block;}
  .controls{margin:6px 0 16px; display:grid; gap:10px;}
  .tabs{display:flex; flex-wrap:wrap; gap:6px;} .row2{display:flex; flex-wrap:wrap; gap:8px; align-items:center;}
  .tabs button,.chip{font:inherit; font-size:13px; padding:7px 13px; border-radius:999px; border:1px solid var(--line); background:transparent; color:var(--slate); cursor:pointer;}
  .tabs button[aria-selected=true],.chip[aria-pressed=true]{background:var(--brass-tint); border-color:var(--brass); color:var(--brass-strong);}
  .tabs button:focus-visible,.chip:focus-visible,.budget input:focus-visible{outline:2px solid var(--brass); outline-offset:2px;}
  .budget{display:flex; align-items:center; gap:10px; font-size:13px; color:var(--slate); margin-left:auto;} .budget input{width:170px; accent-color:var(--brass);} .budget output{min-width:86px; color:var(--ink); font-family:"Geist Mono",monospace; font-size:12.5px;}
  .job{margin-top:14px;} .js .job[hidden]{display:none;} .jfor{color:var(--slate); font-size:14px; margin:0 0 6px;}
  .best{min-height:26px; font-size:14px; margin:4px 0 10px;} .best b{color:var(--brass-strong); font-family:"Geist Mono",monospace; font-weight:600;}
  .jgrid{display:grid; grid-template-columns:minmax(0,1.05fr) minmax(0,1fr); gap:22px; align-items:start;} @media (max-width:900px){.jgrid{grid-template-columns:1fr;}}
  .heat{overflow-x:auto;} .heat table{border-collapse:separate; border-spacing:3px; font-family:"Geist Mono",monospace; font-size:12px;}
  .heat th,.heat td{padding:0; text-align:center; border:0;} .heat tbody th{text-align:left; padding-right:10px; font-weight:500; text-transform:none; white-space:nowrap;}
  .heat th.bh{height:112px; vertical-align:bottom; font-size:10.5px; font-weight:500; color:var(--slate); text-transform:none; letter-spacing:0;} .heat th.bh span{writing-mode:vertical-rl; transform:rotate(180deg); white-space:nowrap; display:inline-block;}
  .heat td.hc{width:30px; height:28px; border-radius:6px; background:color-mix(in srgb,var(--brass) var(--t,6%),var(--surface-raised)); color:color-mix(in srgb,var(--ink) 92%,transparent); cursor:default;}
  .heat td.hc.none{background:transparent; color:var(--line);} .heat td.hc:hover,.heat td.hc:focus-visible{outline:2px solid var(--ink); outline-offset:1px;}
  .heat td.mr,.heat td.pr{color:var(--slate); padding:0 6px; white-space:nowrap;} .heat tr.extra{display:none;} .js .heat tr.extra{display:table-row;} .heat tr[hidden]{display:none !important;}
  .me{color:var(--brass); font-size:10px;}
  .vmap{margin:0;} .vmap svg,.bump svg,.eci svg{width:100%; height:auto; display:block;} .vmap figcaption,.bump figcaption,.eci figcaption{font-size:12.5px; color:var(--slate); margin-top:8px;}
  .ax{fill:var(--slate); font:11px "Geist Mono",monospace;} .gl{stroke:var(--line); stroke-width:1;} .pl{fill:var(--ink); font:11px "Geist Mono",monospace;}
  .fr{fill:none; stroke:var(--brass); stroke-width:1.5; stroke-dasharray:5 4; opacity:.8;}
  .pt circle{stroke:var(--surface); stroke-width:1.5; transition:opacity .15s, r .15s;} .pt.la circle{fill:var(--chart-a);} .pt.lb circle{fill:var(--chart-b);} .pt.lgl circle{fill:var(--good);} .pt.lo circle{fill:var(--slate);}
  .pt.tested circle{stroke:var(--ink); stroke-width:2.2;} .pt.dim{opacity:.18;} .pt:hover circle,.pt:focus-visible circle{r:8;} .pt:focus-visible{outline:none;}
  .lg{display:inline-flex; align-items:center; gap:5px; margin-right:12px;} .lg i{width:9px; height:9px; border-radius:50%; display:inline-block;} .lg.la i{background:var(--chart-a);} .lg.lb i{background:var(--chart-b);} .lg.lgl i{background:var(--good);} .lg.lo i{background:var(--slate);} .lg.fl i{width:16px; height:0; border-top:2px dashed var(--brass); border-radius:0;}
  .legendline{font-size:12.5px; color:var(--slate); margin-top:14px;}
  .bump{margin:18px 0 0;} .ln{--c:var(--chart-a); cursor:pointer; transition:opacity .15s;} .ln polyline{fill:none; stroke:var(--c); stroke-width:3; stroke-linejoin:round;} .ln circle{fill:var(--surface-raised); stroke:var(--c); stroke-width:2.5;}
  .ln .bn{fill:var(--ink); font:600 9.5px "Geist Mono",monospace; pointer-events:none;} .ln .ll{fill:var(--c); font:600 12px "Geist Mono",monospace;} .ln .ls{fill:var(--slate); font:10.5px "Geist",sans-serif;}
  .bump svg:hover .ln:not(:hover):not(:focus-visible){opacity:.2;} .ln:focus-visible{outline:none;} .ln:focus-visible polyline{stroke-width:5;}
  .eci{margin:18px 0 0;} .ec line{stroke:var(--slate); stroke-width:2.5; opacity:.55;} .ec circle{fill:var(--chart-b);} .ec .el{fill:var(--ink); font:12px "Geist",sans-serif;}
  .ec.tested circle{fill:var(--brass); stroke:var(--ink); stroke-width:2;} .ec:hover line,.ec:focus-visible line{opacity:1;} .ec:focus-visible{outline:none;}
  details.method{margin-top:36px; border-top:1px solid var(--line); padding-top:14px;} details.method summary{cursor:pointer; font-weight:600; color:var(--slate);}
  .tip{position:fixed; z-index:50; pointer-events:none; background:var(--surface-raised); color:var(--ink); border:1px solid var(--line); border-radius:8px; padding:7px 10px; font:12px "Geist Mono",monospace; box-shadow:var(--shadow); max-width:340px; opacity:0; transition:opacity .1s;}
  .tip.on{opacity:1;}
  @media (prefers-reduced-motion:reduce){.pick,.pt circle,.ln{transition:none;}}
"""

JS = r"""
(function(){
  var root=document.getElementById('explore'); if(!root) return;
  document.documentElement.classList.add('js');
  var panels=[].slice.call(root.querySelectorAll('.job')), budgets=root.querySelector('.panels').dataset.budgets.split(',').map(Number);
  var st={job:panels[0].dataset.job, lab:'all', cap:Infinity};
  var tip=document.createElement('div'); tip.className='tip'; tip.setAttribute('role','tooltip'); document.body.appendChild(tip);
  function show(e){var t=e.target.closest('[data-tip]'); if(!t){tip.classList.remove('on'); return;}
    tip.textContent=t.dataset.tip; tip.classList.add('on'); var x=(e.clientX||t.getBoundingClientRect().left)+14, y=(e.clientY||t.getBoundingClientRect().top)+14;
    var w=tip.offsetWidth; if(x+w>innerWidth-8) x=innerWidth-w-8; tip.style.left=x+'px'; tip.style.top=y+'px';}
  ['mousemove','focusin'].forEach(function(n){document.addEventListener(n,show);}); ['mouseout','focusout'].forEach(function(n){document.addEventListener(n,function(e){if(!e.relatedTarget||!e.relatedTarget.closest||!e.relatedTarget.closest('[data-tip]')) tip.classList.remove('on');});});
  function ok(el){var out=el.dataset.out; return (st.lab==='all'||el.dataset.lab===st.lab) && (st.cap===Infinity || (out!=='' && +out<=st.cap));}
  function apply(){
    panels.forEach(function(p){p.hidden=p.dataset.job!==st.job;});
    var p=panels.filter(function(q){return q.dataset.job===st.job;})[0], shown=0, first=null, pass={};
    [].forEach.call(p.querySelectorAll('tbody tr'),function(r){var good=ok(r); pass[r.dataset.model]=good; r.hidden=!(good && shown<10); if(good){shown++; if(!first) first=r;}});
    [].forEach.call(p.querySelectorAll('.pt'),function(g){g.classList.toggle('dim',!pass[g.dataset.model]);});
    var b=p.querySelector('.best');
    if(first){b.innerHTML='Best'+(st.cap===Infinity?'':' within $'+st.cap+' per million output tokens')+(st.lab==='all'?'':' from '+st.lab)+': <b></b> · mean rank '+first.querySelector('.mr').textContent;
      b.querySelector('b').textContent=first.dataset.model;} else {b.textContent='No model matches this budget and lab.';}
    [].forEach.call(root.querySelectorAll('.tabs button'),function(t){t.setAttribute('aria-selected',t.dataset.job===st.job);});
  }
  root.querySelector('.tabs').addEventListener('click',function(e){var t=e.target.closest('button'); if(t){st.job=t.dataset.job; apply();}});
  [].forEach.call(root.querySelectorAll('.chip'),function(c){c.addEventListener('click',function(){st.lab=c.dataset.lab; [].forEach.call(root.querySelectorAll('.chip'),function(o){o.setAttribute('aria-pressed',o===c);}); apply();});});
  var r=document.getElementById('budget'), o=document.getElementById('budget-out');
  r.addEventListener('input',function(){var v=+r.value; st.cap=v>=budgets.length?Infinity:budgets[v]; o.textContent=st.cap===Infinity?'any price':'up to $'+st.cap+'/M out'; apply();});
  [].forEach.call(document.querySelectorAll('.pick'),function(a){a.addEventListener('click',function(){st.job=a.dataset.job; apply();});});
  var h=location.hash.replace('#job-',''); if(panels.some(function(q){return q.dataset.job===h;})) st.job=h;
  apply();
})();
"""


def render_page(index_html: str, ev: dict, data: dict, base: str) -> str:
    views = [v for jid in JOBS if (v := job_view(ev, jid))]
    tested = tested_models(data)
    intro = ('<section class="wrap-wide page-top"><div class="sec-head"><p class="eyebrow">Intelligence</p><h1>Which model for which job</h1>'
             '<p class="dek">What independent evaluators measured, as a pick per job. Click a card to explore it.</p></div>'
             f'<div class="pick-grid">{"".join(pick_card(v) for v in views)}</div></section>')
    sections = [explore_section(ev, views, tested), bump_section(ev, views, data, tested), eci_section(ev, tested), method_section(ev)]
    return shell(index_html, title=TITLE, description=DESCRIPTION, path="/intel", intro=intro, sections=sections, base=base,
                 extra_css=CSS, script_extra=JS)
