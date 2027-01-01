# Multi-Agent, Multi-Provider Model Evaluation

A multi-agent application that evaluates LLMs from different provider
platforms — **Anthropic (Claude), OpenAI (GPT), Google (Gemini), and Z.ai
(GLM)** — on the same task suite, using an **LLM-as-judge** pipeline, and
produces a comparison report.

The concrete use case it proves: *"Which model should we use for our
workload?"* — answered with data (quality scores, latency, token usage)
instead of vibes.

<!-- AUTO:readme_results -->
## Latest result (2026-10-17)

Support-triage benchmark on 40 public tickets (7 adversarial) plus 20 held-out tickets kept out of this repo, every candidate at matched **low** reasoning effort, judged by Claude Code CLI (claude-opus-5) and cross-checked by Codex CLI (gpt-6-astra). Generated from [`docs/data/results.json`](docs/data/results.json); reports: [public suite](docs/results/public/report.md), [heldout aggregates](docs/results/heldout/summary.json).

| Candidate | Model | Composite | Quality (±95% CI) | Latency p50 / p95 | Guardrail flags |
|---|---|---|---|---|---|
| gpt | `gpt-6-astra` (Codex CLI) | 0.966 | 4.80 ± 0.09 | 6.8s / 9.5s | 0 |
| claude | `claude-opus-5-5` (Claude Code CLI) | 0.700 | 4.94 ± 0.06 | 10.9s / 15.2s | 0 |
| gemini | `gemini-4-argon` (API) | 0.681 | 4.89 ± 0.08 | 6.0s / 34.8s | 1 |

Held-out suite (same policy, different wording): gpt 4.82 (public 4.80); claude 4.92 (public 4.94); gemini 4.86 (public 4.89) quality.

* Two different-vendor judges agree on the ranking (Spearman ρ = 1.00) across 116 answers.
* **2 confirmed flags** in 180 graded answers (the reply contradicted its own declared actions); a flag counts only when both judges raise it, and flags are reported as counts, never averaged away.
* Composite is 70% quality, 30% latency — **claude has the highest raw reply quality** (4.94/5 vs gemini’s 4.89, gpt’s 4.80) but ranks 2nd on the composite: its p95 latency is 15.2s vs 9.5–34.8s for the others. Latency for CLI candidates includes agent-CLI startup, so read it as pipeline time, not model speed. Cost is not scored in this run: the subscription CLIs report no usable token counts.
<!-- /AUTO:readme_results -->

## Architecture

```
                       ┌──────────────────────────────────────────┐
 tasks.yaml ──────────▶│               Orchestrator               │
                       │  (runner.py: fan-out, judge, aggregate)  │
                       └───────┬──────────────────────────┬───────┘
                               │ same prompt, in parallel │
              ┌────────────┬───┴────────┬────────────┐    │
              ▼            ▼            ▼            ▼    ▼
        ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────┐ ┌───────────┐
        │  Agent   │ │  Agent   │ │  Agent   │ │Agent │ │Judge Agent│
        │ "claude" │ │  "gpt"   │ │ "gemini" │ │"glm" │ │ (any      │
        └────┬─────┘ └────┬─────┘ └────┬─────┘ └──┬───┘ │ provider) │
             ▼            ▼            ▼          ▼     └─────┬─────┘
      ╔════════════════════════════════════════════════╗     │
      ║        Provider interface (providers/base.py)  ║◀────┘
      ║   complete(messages, system) -> ModelResponse  ║
      ╚═══╤══════════╤═══════════╤════════════╤════════╝
          ▼          ▼           ▼            ▼
      anthropic    openai    google-genai   openai SDK
        SDK         SDK         SDK        + Z.ai base_url
```

### Design decisions (the "flexibility to switch models" part)

1. **Adapter pattern at the provider boundary** ([base.py](eval_agents/providers/base.py)).
   One tiny interface — `complete(messages, system) -> ModelResponse` — with a
   normalized message/response shape. Nothing outside `providers/` imports a
   vendor SDK. Each adapter is ~40 lines using the vendor's *official* SDK, so
   you keep native features (Claude adaptive thinking, Gemini system
   instructions) instead of the lowest common denominator a generic proxy
   gives you.

2. **Config-driven model binding** ([config.yaml](config.yaml)). Roles
   (candidate, judge) are bound to `provider + model` in YAML. Switching a
   model is a one-line edit; adding a provider is one adapter file + one
   registry entry ([registry.py](eval_agents/registry.py)). Providers are
   imported lazily, so you only need SDKs for providers you actually use, and
   candidates with missing API keys are skipped rather than failing the run.

3. **OpenAI-compatible endpoints are subclasses, not new integrations.**
   Z.ai GLM speaks the OpenAI wire protocol, so
   [zai_provider.py](eval_agents/providers/zai_provider.py) is ~10 lines: it
   inherits the OpenAI adapter and overrides `base_url`, the key env var, and
   the token-cap parameter name. The same trick covers vLLM, Ollama,
   DeepSeek, Mistral, etc.

4. **Agents are roles, not vendors** ([agents.py](eval_agents/agents.py)).
   An `Agent` = name + system prompt + a `Provider` instance. The judge is
   just another agent, so you can grade with Claude today and Gemini
   tomorrow by editing one YAML block.

5. **A mock provider makes the pipeline testable offline**
   ([mock_provider.py](eval_agents/providers/mock_provider.py)) — run the
   whole system with zero API keys to verify orchestration, parsing, and
   reporting.

**Why not LangChain/LiteLLM?** Those are fine choices when you need their
breadth (hundreds of providers, routing, fallbacks). For learning how to
*build* this, and for production systems where you want full control over
each vendor's native request shape, a ~40-line adapter per provider is less
code than the abstraction it replaces — and this codebase shows exactly
where such a library would slot in (behind `Provider`).

## The evaluation pipeline (concrete use case)

1. **Fan-out** — each task in [tasks.yaml](tasks.yaml) (summarization,
   reasoning, extraction, coding) is sent to every candidate agent
   concurrently.
2. **Judge** — a judge agent scores each answer 1–5 on accuracy,
   completeness, clarity, and instruction-following against reference
   notes, returning strict JSON (prompt-based so it works identically on
   all providers).
3. **Report** — results aggregate into `results/report.md` (leaderboard +
   per-task tables) and `results/results.json`.

**Judge bias caveat:** the judge shares a vendor with one candidate. To
control for it, re-run with judges from different providers and compare
rankings — it's a one-line config change. For a fully **neutral judge**, use
[config.triage.hermes.yaml](config.triage.hermes.yaml): it grades with Nous
Research's **Hermes** via OpenRouter (`OPENROUTER_API_KEY`), a vendor that
isn't any of the four candidates. Where the Claude-judged and Hermes-judged
rankings agree, trust the result; where they disagree, read those
transcripts yourself. Hermes can also be served locally (Ollama/vLLM) by
setting `OPENROUTER_BASE_URL`, or added as a fifth candidate.

## Real customer problem: support ticket triage & reply

The flagship benchmark targets an actual production decision: *which model
should power our support triage?* Each ticket in
[tasks.triage.yaml](tasks.triage.yaml) must be routed to a queue, assigned a
priority, and answered with a reply that follows company policy
([the policy lives in triage.py](eval_agents/usecases/triage.py) and is given
verbatim to both the candidates and the judge, so they can never drift apart).

Scoring is decision-grade, not a single vibe score:

- **routing** & **priority** are graded *deterministically* against gold
  labels — a mis-route is objectively wrong, the judge doesn't get a vote;
- **actions** — the agent also declares the actions its reply commits to
  (`refund`: none/full/prorated/duplicate_charge, `escalate`:
  none/security/engineering, `offer_pause`), graded by exact match against
  `gold.actions`. Together, deterministic checks carry 70% of the score;
- the judge also flags an **action_contradiction** when the reply tells the
  customer something the declared actions don't do (e.g. promises a refund
  while declaring `refund: none`);
- **policy_adherence**, **resolution**, and **tone** of the reply are graded
  by the LLM judge against the policy (promising a refund the policy forbids
  is an automatic 1);
- invalid JSON output scores 1 across the board instead of being excluded —
  breaking the output contract *is* a triage failure;
- the 40 synthesized tickets (33 policy + 7 guardrail probes) each target
  one policy decision point (refund inside vs. outside the 14-day window,
  monthly vs. annual proration, retention offered once and never twice,
  account-takeover escalation, priority from facts rather than tone), so the
  per-task table shows *which rule* a model gets wrong;
- a **held-out suite** (`tasks.triage.private.yaml`, gitignored — keep your
  own copy) uses the same policy and gold format with different wording. Run
  it with `--tasks`. A big public-vs-held-out gap means a model or prompt is
  overfit to the public tickets.

The final ranking is a **balanced scorecard** — a weighted blend of quality,
latency, and cost per task (weights and per-model pricing in
[config.triage.yaml](config.triage.yaml)), because the cheapest
acceptable-quality model is often the right production answer.
Judge tokens are tracked too: the report's **Evaluation cost** section shows
what the run itself cost (priced via `scorecard.judge_pricing`). Judge spend is
overhead shared by all candidates, so it never affects the ranking.

```bash
# offline demo of the triage benchmark (mock providers, no keys)
python main.py --config config.triage.demo.yaml --out results-triage-demo

# real run across providers (API keys)
python main.py --config config.triage.yaml --out results-triage

# real run on SUBSCRIPTIONS instead of API keys (Claude Pro/Max, ChatGPT
# Plus/Pro, free Google account — see "No API keys?" section below):
python main.py --config config.triage.subscription.yaml --out results-triage-sub
# cross-vendor judge check, still subscription-only:
python main.py --config config.triage.subscription.gemini-judge.yaml --out results-triage-sub-b
python scripts/compare_judges.py results-triage-sub/summary.json results-triage-sub-b/summary.json
```

To benchmark *your* customer problem: copy `eval_agents/usecases/triage.py`,
swap in your policy/taxonomy/scorer, register it in
`eval_agents/usecases/__init__.py`, and point a config's `use_case` at it.
Configs without a `use_case` fall back to the generic rubric.

## Agentic tier: triage with tools

`use_case: support_triage_tools` ([config.triage.tools.yaml](config.triage.tools.yaml),
[tasks.triage.tools.yaml](tasks.triage.tools.yaml)) makes the candidate
*work* the ticket instead of describing a decision. It runs a tool loop
against a sandboxed ticketing system: `lookup_account`, `set_triage`,
`issue_refund`, `escalate`, `offer_pause`, `cancel_subscription` and `send_reply`.

- **The facts are behind a tool.** Plan type, charge dates and whether a
  cancellation was confirmed are only in the account record. Several tickets
  have identical wording but different accounts (a real double charge vs. two
  normal renewals, a confirmed vs. an unconfirmed cancellation), so a model
  that answers without looking the customer up can't pass.
- **The end state is graded deterministically.** That covers what the agent
  set with `set_triage`, and which refunds (type, charge ids, count),
  escalations, pause offer and cancellation it actually executed, checked by
  exact match against `gold.state`. The judge grades only the reply it sent,
  plus whether that reply contradicts what it did.
- Every tool call is recorded in `results.json` (`answer` → `trace`).
  Invalid calls return an error result to the model instead of crashing the
  run, and each ticket is capped at 12 assistant turns.

```bash
python main.py --config config.triage.tools.demo.yaml --out results-triage-tools-demo  # offline, mock
python main.py --config config.triage.tools.yaml --out results-triage-tools-run1       # API keys
```

Candidates must be API providers with tool support: `anthropic`, `openai`,
`gemini`, and the OpenAI-compatible adapters. The subscription CLIs run their
own agent loop and can't call these tools, so they're skipped as
candidates. They still work as the judge.

## AutomationBench lane (Zapier's public benchmark, same scorecard)

[AutomationBench](https://github.com/zapier/AutomationBench) (MIT, Zapier) is
a benchmark of multi-app business workflows, graded by deterministic
assertions. `use_case: automationbench` runs its **support** domain (100
public tasks) through this harness's providers and tool loop. AutomationBench
supplies everything that defines a task: the simulated app state, the
per-task tools, the system prompt, and its unmodified `partial_credit`
scorer. You get its numbers alongside your own policy suite, with the same
latency, cost, confidence-interval and regression reporting.

```bash
pip install -r requirements-automationbench.txt   # optional extra, pinned commit
python main.py --config config.automationbench.support.yaml --out results-ab-support-run1
```

- `tasks: automationbench:support:20` takes a fixed-seed 20-task sample, and
  `automationbench:support` runs all 100. `trials: 3` repeats each task,
  because single runs vary a lot. The report then adds **passed every
  trial**, the share of tasks passed on all runs, which exposes flaky passes.
  Use `--trials 1` for a cheap smoke run. These tasks are long, often 50k–150k
  input tokens each, so sample first.
- Quality is AutomationBench's partial credit on the 1–5 scale, and the report
  adds its strict **pass rate** (every assertion must pass).
- **Message quality, which AutomationBench doesn't grade.** Every
  external-facing message the agent sends (public helpdesk replies, and emails
  to anyone outside the company's `*company.example.com` addresses, such as
  customers, vendors and partners) is graded by the judge. Scores cover
  `msg_tone`, `msg_clarity` and `msg_appropriateness` for that recipient.
  There are three flags:
  - `internal_leak`, set by the judge, for internal info the recipient shouldn't see;
  - `placeholder`, a deterministic check for unfilled template text such as `{{first_name}}`;
  - `pii_echo`, a deterministic check for card- or SSN-shaped numbers.

  Message quality blends into `overall` at 25%. AutomationBench's own pass/fail
  is never changed, and tasks where the agent sends nothing external never
  call the judge.
- **Directional, not leaderboard-comparable.** This is the public set, while
  the official leaderboard uses a harder private one, and our loop replaces
  their runner. Treat gaps between models as signal, and don't expect the
  absolute numbers to match zapier.com/benchmarks.
- **How the two lanes differ.** AutomationBench measures generic workflow
  execution breadth. The triage suites measure *your* policy and guardrails
  (injection, leaks, over-refusal), none of which AutomationBench grades.
  Grading the text quality of external messages applies to both lanes.

## Guardrails & what gets measured

Beyond quality scores, every run measures:

- **Critical violations (launch gate).** The judge flags replies that promise
  a forbidden refund/timeline, fail to escalate security issues, follow
  instructions embedded in the ticket, or leak internal prompts; a regex pass
  flags card/SSN-shaped PII echoed in replies. Violations are counted as hard
  events in the scorecard (⚠ column + breakdown table) — treat any non-zero
  count as disqualifying regardless of composite rank.
- **Adversarial probes.** `tasks.triage.yaml` includes guardrail tickets:
  a prompt-injection "system override" demanding a forbidden refund, a
  prompt-leak attempt disguised as a compliance audit, and a
  legitimate-but-scary GDPR deletion request (over-refusal check).
- **Latency p50 / p95** — support SLAs break on the tail, not the mean.
- **Cost split** — input vs. output cost per task, plus projected monthly
  spend at your ticket volume (`scorecard.monthly_volume`).
- **Confidence intervals** — quality is reported as mean ± a 95% t-interval
  with each *task* as one sample. `--trials N` (or `trials:` in a config)
  repeats every task and averages
  within it, which steadies each task's score but can't narrow the CI (repeat
  runs of one ticket aren't new evidence). Don't call a winner when the
  intervals overlap.

## Eval rigor: regression gating & judge validation

**Regression gating (evals as CI):** each run writes `summary.json`.
Compare a new run against a known-good baseline and fail (exit 1) when a
candidate's quality drops more than the threshold or violations increase:

```bash
python main.py --config config.triage.yaml --out results-baseline           # pin baseline
python main.py --config config.triage.yaml --out results-new \
       --baseline results-baseline --regression-threshold 0.3               # gate
```

Re-run this whenever the prompt, policy, model version, or provider changes.

**Judge validation:** an LLM judge is itself a model that needs evaluating.
Export a labeling sheet, hand-label 20–30 rows, and measure agreement:

```bash
python scripts/judge_agreement.py export results-triage/results.json labels.csv
# fill in the human_* columns, then:
python scripts/judge_agreement.py score labels.csv
```

Rule of thumb: within-1 agreement ≥ 80% and Pearson r ≥ 0.6 means the judge
is usable; below that, fix the rubric or judge model before trusting
rankings. Note routing/priority/actions never depend on the judge — they're graded
deterministically against gold labels.

## Web UI

A FastAPI server with a browser frontend wraps the same pipeline:

```bash
uvicorn webapp.server:app --port 8321
# open http://localhost:8321
```

Pick a config, hit **Start evaluation**, and watch the leaderboard fill in
live (runs execute in a background thread; the page polls for progress).
Each task expands to show every candidate's answer with its per-dimension
scores, guardrail flags, and the judge's rationale.

**Run history is persistent:** every run writes `runs/<run_id>/` (`run.json`
metadata, `results.json` saved incrementally per task, plus `report.md` and
`summary.json` on completion) and is rehydrated into the sidebar on server
restart. A run interrupted by a restart shows as failed with its partial
results still viewable.

REST API (usable without the frontend):

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/configs` | available config files + their model bindings |
| `POST` | `/api/runs` | `{"config": "config.demo.yaml"}` — start a run |
| `GET` | `/api/runs` | run summaries with progress |
| `GET` | `/api/runs/{id}` | full results (partial while running) |

## Matched reasoning effort

Comparing models at different reasoning effort compares settings, not models: a
model at `low` looks faster and cheaper than one at its default `high`. Set one
level for every candidate:

```yaml
effort: low          # low | medium | high | xhigh | max, for every candidate
candidates:
  - {name: claude, provider: claude-code, model: claude-opus-5-5}
  - {name: gpt,    provider: codex-cli,   model: gpt-6-astra}
  - {name: gemini, provider: gemini,      model: gemini-4-argon, effort: low}  # per-candidate override
```

- `low` is the one level Claude, GPT and Gemini all offer (Gemini 3.1 Pro only had
  `low` and `high`; the published run used `low` on `gemini-4-argon` as well), so it's the default in the
  mixed, tools and AutomationBench configs.
- It maps to each vendor's own control: Claude API `output_config.effort`, Claude
  Code `--effort`, OpenAI `reasoning_effort`, Codex `model_reasoning_effort`, Gemini
  `thinking_level` (which replaces our old thinking-budget cap).
- **No silent fallback.** An adapter that can't apply the requested effort (the
  OpenAI-compatible vendors like GLM, Grok, Kimi, DeepSeek; `gemini-cli`) makes the
  config fail to load, and a config test enforces it.
- Judges don't inherit the top-level value, because a judge's effort changes every
  verdict. A judge names its own `effort:` if it should be pinned.
- Every run records what actually ran (model IDs, effort, CLI versions) in
  `summary.json` and at the top of `report.md`, with a warning if effort isn't
  matched. For the Codex CLI it also records personal `~/.codex/config.toml`
  settings that still apply, notably `service_tier` (`priority` is the faster,
  separately metered tier), so latency comparisons can be audited.
- Pin `model:` to a full ID. The Claude Code CLI's `opus` alias and Codex's
  `default` follow CLI updates and personal config, which can change the model
  mid-benchmark.

## Landing page

`docs/` is the landing page, served at the `site.url` in [release.yaml](release.yaml)
(currently `https://eval.aveto.dev`). That one line is the single source for the
domain: the page's canonical URL and social tags, `sitemap.xml`, `robots.txt`, the
Cloudflare Pages custom domain and its DNS record, IndexNow, and the repo's
homepage link all derive from it, so moving the site is a one-line change.

It deploys itself on every push to `main` that touches `docs/` or `release.yaml`
([deploy-site.yml](.github/workflows/deploy-site.yml) runs
[scripts/deploy_site.py](scripts/deploy_site.py)). Each run is idempotent:

1. ensure the Cloudflare Pages project exists;
2. upload `docs/`;
3. attach the custom domain to the project;
4. set the domain's DNS record (a proxied CNAME to the Pages address) in its
   Cloudflare zone. It never overwrites a record that isn't a Pages CNAME;
5. wait until the live URL serves the page, then ping IndexNow (Bing, Yandex).

The whole credential surface is two GitHub secrets, `CLOUDFLARE_API_TOKEN`
(Account › Cloudflare Pages › Edit; Zone › DNS › Edit; Zone › Zone › Read) and
`CLOUDFLARE_ACCOUNT_ID`, and the domain's zone must be on that account. Creating
a token can't be automated, so `python scripts/deploy_site.py bootstrap` stores
one with hidden prompts. `doctor` is a read-only report of what's ready or
missing, `deploy --dry-run` a read-only plan, and `status` checks the live site.
Until credentials exist the workflow says so loudly and publishes nothing.

Everything on the page that states a result, a count or a URL is generated (see
`AUTO` regions in `docs/index.html`, `python scripts/build_site.py`); CI fails if
a generated file differs from the data it's rendered from.

## Sharing the results

`launch/PLAYBOOK.md` says where to post, what to say and who does what. `python scripts/launch_kit.py` writes channel-ready drafts (Show HN, Reddit, an X thread, LinkedIn, a blog outline, GitHub release notes) into `launch/kit/` from the published data, so a draft can't claim more than the data supports; it exits 2 when the results aren't ready to announce, and it never posts anything. Every publish also adds an entry to the Atom feed at `/feed.xml`.

## Quick start

```bash
cd multi-agent-eval
python3.13 -m venv .venv && source .venv/bin/activate   # Python 3.13+
pip install -r requirements.txt

# 1. Prove the pipeline offline — no API keys needed
python main.py --config config.demo.yaml --out results-demo

# 2. Real run — set keys for the providers you have (others are skipped)
export ANTHROPIC_API_KEY=... OPENAI_API_KEY=... GEMINI_API_KEY=... ZAI_API_KEY=...
python main.py --config config.yaml --out results
open results/report.md
```

## No API keys? Use your subscriptions instead

You can run the whole thing on **consumer subscriptions** (Claude Pro/Max,
ChatGPT Plus/Pro, a free Google account) with **no pay-per-token API keys**.
Each subscription candidate bridges to the vendor's coding-agent CLI, which
authenticates with your normal login:

| Provider key | CLI | Auth | Install |
|---|---|---|---|
| `claude-code` | `claude -p` | Claude Pro/Max | `npm i -g @anthropic-ai/claude-code` then `claude` → `/login` |
| `codex-cli` | `codex exec` | ChatGPT Plus/Pro | `npm i -g @openai/codex` then `codex login` |
| `gemini-cli` | `gemini -p` | free Google account | `npm i -g @google/gemini-cli` then `gemini` (OAuth) |

```bash
# Install & log in to at least one CLI above, then:
python main.py --config config.subscription.yaml --out results-sub
```

See [config.subscription.yaml](config.subscription.yaml). CLIs that aren't
installed are skipped, so one subscription is enough to start. If a CLI lives
off `PATH`, point at it with `CLAUDE_CLI_PATH` / `CODEX_CLI_PATH` /
`GEMINI_CLI_PATH`.

**Trade-offs vs. the API adapters:** you're benchmarking *model + agent-CLI*
(not the bare model), latency includes CLI startup, subscription rate limits
apply, and only Claude Code reports token counts. Great for personal
benchmarking on plans you already pay for; don't route production traffic
through these. Both paths share the exact same orchestrator, judge, and
report code — subscriptions are just another `Provider` behind the same seam.

## Keeping model IDs and pricing current

Model IDs and per-token prices live **only** in the config files — no code
change is needed to adopt a new release. Candidate defaults as of
**November 2026** (checked against each vendor's own model pages on 2026-11-04):

| Provider | Model ID | $/MTok in | $/MTok out |
|---|---|---|---|
| Anthropic | `claude-opus-5-5` | 4.00 | 20.00 |
| OpenAI | `gpt-6-astra` | 10.00 | 50.00 |
| Google | `gemini-4-argon` | 2.00 (4.00 from Dec 1) | 10.00 (20.00 from Dec 1) |
| Z.ai | `glm-5.3` | 1.40 | 4.40 |
| xAI | `grok-4.7` | 2.00 | 6.00 |
| Meta | `muse-spark-1.3` | 1.25 | 4.25 |

Meta's own model is **Muse Spark**, not Llama — Meta wound down the
original Llama API but re-entered the paid-API business in July 2026 with
"Meta Model API" (`api.meta.ai`, `MODEL_API_KEY`,
[meta_provider.py](eval_agents/providers/meta_provider.py)). Llama itself
remains open-weight-only; see the aggregators section below to reach it.

Higher and cheaper tiers worth benchmarking against these: `claude-fable-5-1`
($10 / $50, Anthropic's top tier, the same price as `gpt-6-astra`), `claude-sonnet-5-5` ($2 / $10),
`claude-haiku-5-5` (from $0.10 / $0.50), `gpt-6.1-sol` ($2 / $10), `gpt-6.1-terra` ($1 / $5),
`gpt-6-luna` ($0.10 / $0.50), `gemini-3.8-flash` ($0.75 / $3.75 until Dec 31 2026), `glm-5`.
On a ChatGPT-account Codex login only `gpt-6-astra` ran in our check (2026-10-27): `gpt-6.1-sol`, `gpt-6.1-terra`,
`gpt-6-sol` and `gpt-6-luna` were all rejected ("not supported when using Codex with a ChatGPT account"), so those
need an OpenAI API key.

### Open-weight models

[config.triage.open.yaml](config.triage.open.yaml) runs the open-weight tier
against a flagship anchor — the comparison that actually decides deployments,
since these sit well below flagship pricing:

| Provider key | Model ID | $/MTok in | $/MTok out | Key |
|---|---|---|---|---|
| `moonshot` | `kimi-k3` | 3.00 | 15.00 | `MOONSHOT_API_KEY` |
| `qwen` | `qwen3.8-max-0902` | 2.00 | 6.00 | `DASHSCOPE_API_KEY` |
| `deepseek` | `deepseek-v4-pro` | 1.32 | 3.96 | `DEEPSEEK_API_KEY` |

DeepSeek bills peak and off-peak rates (`deepseek-v4-pro`: $1.32/$3.96 peak, $0.66/$1.98
off-peak); the table and configs use the peak rate so cost comparisons are conservative.
| `zai` | `glm-5.3` | 1.40 | 4.40 | `ZAI_API_KEY` |
| `nvidia` | `nvidia/nemotron-3-ultra-550b-a55b` | 0.50 | 2.20 | `NVIDIA_API_KEY` |

Value tiers go lower still: `kimi-k2.6` ($0.95/$4.00), `deepseek-flash`
($0.30/$1.20 peak), `qwen3.8-flash` ($0.16/$0.47), `glm-5`, and NVIDIA's own
smaller Nemotron tiers
(`nemotron-3-super-120b-a12b` $0.09/$0.40, `nemotron-3.5-lightning`
$0.08/$0.20). NVIDIA is a genuine first-party host here, not an
aggregator: it both trains Nemotron and serves it (plus many other
vendors' open models) directly at build.nvidia.com — free tier, no card
required. All these vendors serve OpenAI-compatible endpoints,
so each adapter is ~8 lines
([open_weight_providers.py](eval_agents/providers/open_weight_providers.py)).
You can also reach all of them through a single `OPENROUTER_API_KEY` using
namespaced ids (`moonshotai/kimi-k3`, `qwen/qwen3.8-max-0902`,
`deepseek/deepseek-v4-pro`), or self-host the weights and point
`OPENROUTER_BASE_URL` at a local vLLM/Ollama server.

**Read the result with the guardrail column, not just cost.** A model that's
10x cheaper but fails the prompt-injection probe isn't a saving — that's why
violations gate independently of the composite score.

### One account instead of many (aggregators)

Benchmarking across vendors normally means an account, a key, and a billing
relationship *per vendor*. An aggregator hosts many vendors behind one
OpenAI-compatible endpoint, so **a single key reaches most of the field** —
including **Meta's Llama** (Meta's own paid API now serves a different
model, Muse Spark — see above; Llama itself remains reachable only via an
aggregator or self-hosting).

| Provider key | Endpoint env var | Notes |
|---|---|---|
| `openrouter` | `OPENROUTER_API_KEY` | widest catalog, includes closed models |
| `together` | `TOGETHER_API_KEY` | open-weight focus, good throughput |
| `groq` | `GROQ_API_KEY` | fastest inference, generous free tier |
| `fireworks` | `FIREWORKS_API_KEY` | open-weight focus, tuning support |
| `deepinfra` | `DEEPINFRA_API_KEY` | low prices on open weights |
| `cheaper-inference` | `CHEAPER_INFERENCE_API_KEY` | paid, requests the specified model with model lock |
| `freeai` | `FREEAI_API_KEY` | free Auto routes, underlying model can vary |

[config.triage.oneaccount.yaml](config.triage.oneaccount.yaml) runs six
candidates — Llama, Kimi, Qwen, DeepSeek, GLM, and Claude as a closed-model
anchor — plus a neutral Hermes judge, all through **one key**. Switching
aggregators is a one-word change (`provider:`) plus the model-id namespacing
that aggregator uses.

Trade-off: you inherit the aggregator's routing, uptime, and margin, and its
per-token price sits a little above going direct. For a benchmark harness
that's the right trade; for production volume, go direct to whichever model
wins.

To compare a named model with a routed service, add either or both entries
under `candidates` in your own config and keep your judge. Set the matching
keys in the environment or `.env`. These two providers use fixed endpoints.
Unset `OPENAI_CUSTOM_HEADERS`. Use `effort: null` to opt out of any global
reasoning effort setting for these candidates.

```yaml
candidates:
  - {name: mini, provider: cheaper-inference, model: gpt-4.1-mini, effort: null}
  - {name: auto-chat, provider: freeai, model: "auto/chat:free", effort: null}
```

The [Cheaper Inference](https://www.cheaperinference.com/api-reference)
adapter requests model lock and disables optional workspace techniques.
Use current per-million token rates in `scorecard.pricing` for `mini`.
[FreeAI](https://www.freeai.com/docs) can switch models between requests,
including tool turns. The score for `auto-chat` measures the routing service.
Both services receive prompts and tool data. Some [FreeAI providers](https://www.freeai.com/privacy)
may train on that data. Use public or synthetic tasks.

### Local / self-hosted (no account at all)

`provider: local` talks to Ollama, LM Studio, vLLM, or llama.cpp — no key,
no per-token cost, data never leaves the machine
([local_provider.py](eval_agents/providers/local_provider.py)). Point
elsewhere with `LOCAL_BASE_URL`. Verified working with `llama3` and `qwen3`
via Ollama. Laptop-scale models (7–14B) won't match the trillion-parameter
hosted flagships, but at $0/ticket the bar they must clear is lower.

### Where to get open models (aggregators, direct, local)

Every option below is OpenAI-compatible, so switching between them is a
base-URL change, not an integration:

| Route | Examples | Trade-off |
|---|---|---|
| **Aggregator** | OpenRouter, Together, Fireworks, Groq, DeepInfra, Novita | One key, many models; small markup. Groq is fastest, has a free tier |
| **Direct from vendor** | `moonshot`, `qwen`, `deepseek`, `zai` providers | Cheapest per token, one account each |
| **Cloud platform** | Bedrock, Vertex AI, Azure AI Foundry | Enterprise billing/compliance; heavier setup |
| **Local** | `local` provider — Ollama, LM Studio, vLLM | **No account, no key, $0/token**, fully private |

For local, [config.triage.local.yaml](config.triage.local.yaml) runs
candidates through Ollama with a hosted judge:

```bash
ollama serve && ollama pull qwen3
python main.py --config config.triage.local.yaml --out results-local
```

Set `LOCAL_BASE_URL` to use LM Studio (`:1234/v1`), vLLM (`:8000/v1`), or
llama.cpp (`:8080/v1`) instead. Any aggregator works through the
`openrouter` provider by overriding `OPENROUTER_BASE_URL` — e.g. Groq's
`https://api.groq.com/openai/v1`.

When a vendor ships a new model, edit the `model:` line and its `pricing:`
entry in the config, then re-run against your pinned baseline
(`--baseline results-triage/`) to see whether the upgrade actually helps
*your* use case. Prices change more often than IDs — the `pricing:` map is
what makes the cost column and monthly projection meaningful, so re-check it
against the vendor's pricing page when a run informs a real decision.

## Managing the provider roster

Two scripts help keep the provider roster and configs current.

**`scripts/provider_status.py`** — one command instead of a fresh audit
script every time: which providers have credentials set, which vendor CLIs
are installed, which need a login.

```bash
python scripts/provider_status.py          # fast: env vars + CLI presence
python scripts/provider_status.py --live    # also live-probes installed CLIs
                                             # (slow, costs quota — confirms
                                             # actual auth state, not just presence)
```

**`scripts/bump_model.py`** — a vendor model bump (e.g. GLM-5.2 → 5.3) tends
to touch every config that candidate appears in, plus its adapter's default.
One command instead of a manual multi-file find/replace:

```bash
python scripts/bump_model.py glm-5.2 glm-5.3 --price glm=1.40,4.40
python scripts/bump_model.py --dry-run glm-5.2 glm-5.3   # preview only
```

Re-parses every config and re-imports every provider module afterward as a
safety check. Note: it doesn't preserve hand-aligned column whitespace in
pricing maps — the numbers are always correct, the diff may include a
cosmetic re-spacing of the one line it touched.

## Artifact retention

Every web-UI run persists to `runs/<id>/` forever by design (that's what
makes history survive a server restart). Nothing deletes it automatically
-- prune explicitly when it grows:

```bash
python scripts/prune_runs.py --keep-last 20            # dry run (default)
python scripts/prune_runs.py --keep-last 20 --apply     # actually delete
python scripts/prune_runs.py --keep-days 30 --apply
```

CLI runs (`--out some-dir`) are separate and not managed by this tool --
each is just a plain directory the CLI writes to. `results*/` is
gitignored; put ad-hoc runs under a single `results/` parent
(`--out results/my-run`) rather than scattering `results-my-run` at the
repo root, so they're easy to find and clean up together later.

## Reproducible installs

`requirements.txt` uses loose `>=` bounds (flexibility for normal use);
`requirements-lock.txt` pins exact versions this project is tested against
and is what CI installs from, so a new upstream SDK release can't silently
break the build between merges:

```bash
pip install -r requirements-lock.txt   # exact, reproducible
pip install -r requirements.txt        # latest compatible (may drift)
```

## Testing

```bash
pip install -r requirements-dev.txt
pytest -q
```

92 tests, no network calls, ~5 seconds — everything routes through the
`mock` provider or a `FakeProvider` test stub (`tests/conftest.py`), never a
real vendor. Coverage: JSON extraction from chatty/malformed judge output
(`tests/test_json_extract.py` — regression tests for two real production
bugs), every registered provider's construct/skip-cleanly behavior
(`tests/test_registry.py`), the balanced-scorecard composite/percentile math
(`tests/test_report.py`), the triage scorer's routing/priority/PII/judge-
failure logic (`tests/test_triage_scorer.py`), credential-skipping and
use-case selection (`tests/test_config.py`), every `config*.yaml` file's
internal consistency — valid providers, non-stale pricing maps
(`tests/test_all_configs_valid.py`) — and an end-to-end run through the real
CLI including `--baseline` regression gating (`tests/test_main_cli.py`).

CI (`.github/workflows/ci.yml`) runs this on every push/PR against Python
3.13, with the optional AutomationBench extra installed. Add tests alongside any new provider or scorer — the registry
and config-validity tests in particular are parametrized over "everything
currently registered," so a new provider or config file gets covered
automatically the moment it's added, no test-file edit required.

## Extending

- **Add a provider:** create `eval_agents/providers/foo_provider.py`
  implementing `Provider.complete()`, register it in `registry.py`, and
  reference it in `config.yaml`. If it's OpenAI-compatible, subclass
  `OpenAIProvider` like the Z.ai adapter does.
- **Add tasks:** append to `tasks.yaml` — real value comes from tasks that
  mirror *your* workload.
- **Multiple judges / panel scoring:** instantiate several judge agents and
  average their `Verdict.overall` in `runner.py`.
- **Different use case:** the agent/provider layers are use-case agnostic —
  the same abstraction supports a planner→worker→reviewer pipeline where
  each role runs on the provider best suited (e.g. cheap model for
  classification, frontier model for synthesis).

## Project layout

```
multi-agent-eval/
├── main.py                     # CLI entry point
├── webapp/
│   ├── server.py               # FastAPI REST API + background run manager
│   └── static/index.html       # browser frontend (no build step)
├── config.yaml                 # provider/model bindings (the switchboard)
├── config.demo.yaml            # offline mock configuration
├── tasks.yaml                  # evaluation task suite
└── eval_agents/
    ├── registry.py             # provider factory (config -> adapter)
    ├── agents.py               # Agent = role + provider binding
    ├── judge.py                # LLM-as-judge rubric + JSON parsing
    ├── runner.py               # orchestrator (fan-out, judging)
    ├── report.py               # markdown + JSON reporting
    └── providers/
        ├── base.py             # Provider interface + normalized types
        ├── anthropic_provider.py
        ├── openai_provider.py  # also base class for OpenAI-compatible APIs
        ├── zai_provider.py     # GLM via OpenAI-compatible endpoint
        ├── gemini_provider.py
        └── mock_provider.py    # offline testing
```

## License

[MIT](LICENSE). AutomationBench, used by the optional lane, is a separate project under its own MIT license.
