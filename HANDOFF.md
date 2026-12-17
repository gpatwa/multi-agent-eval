# The Model Ledger: handoff (2026-12-17)

Written for a fresh Claude session. This file is tracked in git; do not add secrets to it. The Model Ledger (repo `gpatwa/multi-agent-eval`) is a self-hosted multi-provider LLM evaluation harness whose results flow through an automated pipeline into a generated site at https://eval.aveto.dev (Cloudflare Pages). Reference workload: support-ticket triage (40 public tickets, 20 held-out). The user wants published results accurate, fully automated and presented honestly.

## Rules that carry over
- **Nothing is posted publicly without the user's explicit go-ahead** (Hacker News, Reddit, X, LinkedIn, dev.to, PRs on other people's repos). The user posts; drafts are in `launch/kit/` (gitignored). The GitHub release `results-2026-10-17` is already public.
- **Do not run evals that burn tokens.** The user stopped a Fable 5.2 run ("it eat token like crazy") and said not to add it. Candidates stay at claude-opus-5-5, gpt-6-astra, gemini-4-argon. Ask before any run that adds a candidate. No API keys for now (AutomationBench and a priced cost lane are parked).
- **Ranking rule:** a flagged model never ranks above a clean one. **Flag rule:** a judge-raised flag counts only when both judges raise it.
- **Automate everything, staff-engineer design.** No manual steps for the user; credentials are the only irreducible one.
- **Verify claims from primary sources with raw `curl`**; summaries of fetched pages are lossy. State only what the data supports. Vendors' pages have machine-readable `.md` versions (append `.md`): `developers.openai.com/api/docs/models/<id>.md`, `aistudio.google.com/docs/models/<id>.md`, `ai.google.dev/gemini-api/docs/pricing.md`, `platform.claude.com/docs/en/models/<slug>/overview.md`.
- **The user wants visual, interactive storytelling, not walls of text** (said 2026-12-17). Charts and controls first, a short caption, detail behind a disclosure.
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Push with `git push origin HEAD:main` then `git push origin HEAD`, and check `gh run list` after (a run takes ~1 minute to register; wait on the head SHA). Use Python, not `sed -i`, on macOS. Never use bare `git stash`. Pronouns: they/them for the user.
- Commit or push only when the user asks; they have asked each time so far ("commit and push", "merge it to main and publish").

## State (2026-12-17)
- Branch `claude/handoff-review-planning-b8ecc2` and `main` carry the same work; `main` also gets a daily bot commit ("Refresh model releases and independent evidence", 06:17 UTC). Always `git fetch` and `git merge --ff-only origin/main` before starting.
- Last user-approved merge: `31b761c` (Intelligence page and Models-page updates), CI and Deploy green, live pages verified. A later commit adds the **Argon deprecation note on the front page** and this handoff (see "Just done"). Full suite: 424 passed, 19 skipped.
- Live: https://eval.aveto.dev (front page), `/models`, `/intel`. Release `results-2026-10-17` public.
- Published run (answers 2026-10-17, effort `low`): rank 1 `gpt-6-astra` (composite 0.97, 0 flags), 2 `claude-opus-5-5` (0.70, 0), 3 `gemini-4-argon` (0.68; confirmed flags 1 public, 1 held-out). Quality: Opus 4.94, Argon 4.89, Astra 4.80. Judges agree on rank (rho 1.00). Cost not scored. Results have not changed since 2026-11-11.
- **A separate session was started (task "Fix Artificial Analysis parser and masked refresh failures") and runs independently.** It has not reported to this session. Check `git log origin/main` and open worktrees before touching `eval_agents/refresh_models.py` or `.github/workflows/refresh-models.yml`, to avoid duplicate work. Nothing from it is merged as of this writing.
- Other worktrees exist (`nice-lewin-e4ebde`, the main checkout); not touched. `.pipeline/` (gitignored) holds partial `claude-fable-*` run dirs from the stopped attempt; harmless.

## What was built this stretch
1. **Models page refresh (2026-12-16 from vendor pages).** Added GPT-6.3 Astra (released 2026-12-11 per OpenAI's changelog, $8/$40), GPT-6.2 Sol, Gemini 4 Neon ($3/$15, no release date given, Google says "November 2026"), Gemini 4 Hydrogen ($1.50/$7.50). Gemini 4 Carbon is now $4/$20. OpenAI GPT-6 Astra and 6.1 Sol are marked "earlier". Gemini 3.8 Flash: $0.75/$3.75 until 2026-12-31, then $1.50/$7.50.
2. **Gemini 4 Argon is deprecated by Google.** No longer selectable in AI Studio; since 2026-12-15 API requests route to `gemini-4-carbon` at Carbon rates. Our published Argon answers are real Argon from 2026-10-17; a re-run would measure Carbon. `docs/data/models.json` marks the entry `"deprecated": {"since": "2026-12-15", "successor": "gemini-4-carbon"}` (validated in `models_page.validate`); `site.generated_files` injects `data["deprecated"]`, and the front-page scoreboard note and the Limits list say so automatically (`site.deprecation_note`, `launch.limitations`). Any tested model with that field gets the same note.
3. **Intelligence page `/intel`** (new, wholly generated, nav link "Intelligence"). Pipeline: `eval_agents/evidence.py` (Epoch AI benchmark zip, CC BY 4.0, plus OpenRouter prices, into `docs/data/evidence.json`; JOBS maps 4 jobs to 21 hand-picked benchmarks with explicit score columns; field = models released on or after 2026-09-01 with at least 8 scored benchmarks) then `eval_agents/intel.py` (ranking: rank per benchmark, mean rank per job, no averaging of scores, coverage at least 60%, close call under 0.5 places, value pick at most 40% of leader's output price and within 3 places). UI: four pick cards, job tabs, budget slider, lab chips, rank heat grid, price-versus-rank value map with best-for-price frontier, bump chart of our three tested models against our run, Epoch index dot plot, method in a `<details>`. Works with JavaScript off (all job panels in the HTML). `models_page.shell(...)` is the shared page shell (`extra_css`, `script_extra`).
4. **Daily refresh** (`.github/workflows/refresh-models.yml`) now also runs `scripts/refresh_evidence.py` (exit 3 on a bad source, no write; the fetch date alone is not a change) and commits `docs/data/evidence.json` and `docs/intel.html` too. It has fired successfully on the new code (`aaafc62`).

## Broken or half-done
- **Artificial Analysis parser is broken** (found 2026-12-16): AA's leaderboard page changed; `parse_artificial_analysis` now gets bare `{slug,name}` stubs (data moved into `{"release":{"slug":...},"name":"... (Max, ...)"}` variant objects). `scripts/refresh_models.py` prints "problem: artificial analysis: no readable rows" and the three AA tables in `models.json` are frozen at 2026-11-13. AA also dropped GPT-6 Astra (lists GPT-6.3/6.2 Astra) and Argon is deprecated, so decide which models its tables cover. Being fixed by the separate session above.
- **Refresh failures are masked:** workflow steps pipe through `| tee` with no `pipefail`, so exit code 3 shows as success. Same session is fixing it (intended: warn in the step summary and fail the job at the end, after the commit step, so good data still ships).
- Fable 5.2 run (stopped by the user, do not resume). Cause of the Claude CLI failures unknown (possibly quota).
- Claude CLI login: works from the Bash tool on 2026-12-16 (`env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL claude ...`); the user's shell exports an invalid `ANTHROPIC_API_KEY`; `release.yaml env_unset` strips it for pipeline runs.
- Models-page limits: Google's benchmark table is hand-transcribed from an image and will not refresh (it also describes Argon, now deprecated); OpenAI's launch post and Arena return 403; no OpenAI vendor benchmark table; open-weight labs not added; `unreviewed` IDs still include GPT-6.2 Astra and older/odd IDs.
- Intelligence-page limits: benchmark choice per job is the author's judgment (`evidence.py`); Epoch's effort settings are not our `low`; Epoch scores are best reported settings; models without OpenRouter prices (e.g. Meta Muse) are not on the value map; one benchmark backs "Factual accuracy".

## Verified vs not verified
- Verified: `.venv/bin/python -m pytest tests -q` = 424 passed, 19 skipped; `python scripts/build_site.py --check` fresh; `/intel` and `/models` render in the browser (desktop and 375px phone width, no page-level sideways scroll, no console errors); tabs, budget slider and lab filter update the grid, map and "best within budget" line; live `/intel` and `/models` served the 2026-12-16 content after deploy.
- Not verified: the front-page Argon note live on https://eval.aveto.dev (check after the deploy); light-theme appearance of `/intel`; keyboard-only use of the charts beyond focus styles; screen-reader behaviour of the SVG charts (they have `aria-label`s and `data-tip` text only).

## Decisions worth knowing
- Dark "instrument panel" design; MIT license; site domain `eval.aveto.dev` via `release.yaml` `site.url`.
- Held-out ticket text and IDs are never published (aggregates only).
- Claims policy: vendor-reported benchmarks are labelled and kept apart from measured results; scores never averaged across benchmarks; independent sources preferred; effort mismatches are flagged.
- Flags: `policy_critical` and `action_contradiction` are judge-raised; `pii_echo` is code-raised and counts alone. All Argon flags are `action_contradiction`.
- Gemini 4 Carbon, Gemini 4 Neon, GPT-6.3 Astra and Claude Fable 5.2 exist and are NOT tested here; the Models page says so.

## Gotchas
- `scripts/pipeline.py tick --publish` commits by itself (docs, history, README, feed). Commit code first, then tick, then push all together, or CI fails on the intermediate commit.
- `generated` in `results.json` is publish time; `run_date` is when the answers were produced; pages use `run_date`.
- Never hand-edit AUTO regions in `docs/index.html`/README, or `docs/models.html`, `docs/intel.html`, `sitemap.xml`, `robots.txt`, `feed.xml`; run `python scripts/build_site.py` (`--check` verifies). `tests/test_site.py` renders with `deprecated` injected the same way `generated_files` does.
- Cloudflare and some vendors block Python's default User-Agent; every HTTP call sets one. Do not print huge parsed dicts to the terminal (a debug print of AA's rows wasted a lot of context).
- Reveal-on-scroll animation (`.reveal`) makes screenshots look dim or empty mid-transition; force `opacity:1` in the page before judging a screenshot.
- Preview: `.claude/launch.json` has a `docs` entry (static server on port 8402); open `/intel.html`, `/models.html` (no clean URLs locally).
- `.gitignore` has `results*/`; `docs/results/` is un-ignored. Do not delete `results-*/` run directories. `scripts/bump_model.py` is unsafe for ID prefixes.

## Next actions
1. After the push, confirm CI and Deploy are green and the front page shows the Argon note (needs go-ahead: no).
2. Check on the separate AA/workflow session; when it lands, re-run the suite, `build_site.py --check`, and `refresh_models.py` and confirm the AA tables update (needs go-ahead: no; merging its work is the user's call).
3. User decides whether to post the launch drafts (`launch/PLAYBOOK.md` order: Show HN, then X/LinkedIn, one Reddit sub). Before posting re-check vendor pages: the likely "why not the latest?" questions are now GPT-6.3 Astra, Gemini 4 Carbon/Neon and Fable 5.2 (needs go-ahead: yes, never post for the user).
4. Optional, only if asked: add GPT-6.2 Astra and other unreviewed IDs to the Models page; open-weight labs from verified primary pages; test Carbon/Neon/GPT-6.3 (token cost: ask first; the user declined Fable 5.2); a "Neon vs Argon" refresh of the Google vendor table.
5. Optional, never answered: make the Codex `service_tier` overridable for the judge only (`-c service_tier=...` in `CodexProvider`) so published GPT latency stays comparable (needs go-ahead: yes).
