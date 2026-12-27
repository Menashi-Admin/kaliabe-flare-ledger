# Flare Tracker audit: cut the bloat, lead with the data history

Card t_a13b405e · 2026-12-24 · Architect (Claude Opus, Claude subscription route)

## Summary

- The live site already has a strong proof record: 69 days of daily NASA FIRMS pulls and 68 days of news pulls, all committed to the public repo by a bot. No page shows it. The home is a 4.8 to 5.0 MB map and ledger, and the news feed is pulled every day but rendered nowhere.
- The branch `feat/provenance-slim` makes a static "Data history" page the home. It is built from git history and the Actions run record, 140 KB over 5 requests. The old home moves to `ledger.html` unchanged.
- Preview (noindex): https://kaliabe-flare-preview.pages.dev/ . Production and main are untouched.
- Removals are proposed below and still need D O's approval. Nothing has been deleted.

## 1. Evidence inventory (every number counted, with source)

Counted 2026-12-24 from `origin/main` at `00eb1ed` and the GitHub REST API. Raw pulls are in `audit/evidence/`, and the build output is in `web/public/data/provenance.json` on the branch.

| Evidence | Count | Source / how to verify |
|---|---|---|
| Commits touching `web/public/data/live/live_thermal.json` | 70 (69 by `kaliabe-live-bot`, 1 by hand: `6cceb34`, 2026-10-17) | `git log -- web/public/data/live/live_thermal.json` |
| Commits touching `web/public/data/news/feed.json` | 69 | `git log -- web/public/data/news/feed.json` |
| Commits by `kaliabe-live-bot`, whole repo | 136 of 173 on main | `git log --format=%an \| sort \| uniq -c` |
| live-thermal.yml runs | 69 (68 schedule, 1 dispatch); final conclusion success on all 69 | `gh api .../actions/workflows/live-thermal.yml/runs` |
| live-thermal runs that needed a re-run | 2: run #1 on 2026-10-17 and run #69 on 2026-12-24. On both, attempt 1 failed at "Pull FIRMS and update the live summary" with `[Errno 101] Network is unreachable` (12-24: three in-script retries also failed). Attempt 2 succeeded both times. | `/actions/runs/38996263890/attempts/1`, `/actions/runs/51602643253/attempts/1`; error lines copied to `data/provenance/runs.json` before the logs expire |
| news-feed.yml runs | 67, all success, no re-runs | API, as above |
| UTC days with no thermal run | 2 (2026-12-01, 2026-12-14). Gaps between snapshots: 31.7 h and 28.4 h. | Timeline in provenance.json |
| UTC days with no news run | 3 (2026-12-01, 12-10, 12-14) | as above |
| Scheduled thermal runs vs daily slots | 68 runs for 68 slots (2026-10-18 to 12-24). The empty days come from late starts, not dropped runs. | as above |
| Scheduler lateness (thermal) | median 8.3 h after the 06:30 UTC slot, max 17.4 h | `run_started_at` minus slot |
| Longest gap between thermal snapshots | 31.7 h (2026-11-30 19:39 to 12-02 03:23 UTC) | commit timestamps |
| Nightly record reconstructed | 77 UTC nights, 2026-10-09 to 2026-12-24 (the first pull pulled 7 days) | Union of `firms_history.json` across all 70 commits. The file itself keeps only 30 nights. |
| Ledger sites seen on at least one VIIRS night pass within 1 km | 141 of 476 | same union |
| GFMR sites flaring in 2025 / seen live / not seen | 249 / 139 / 110 | seed `last_year==2025 and latest_year_vol_m3>0` |
| Sites seen live but not in GFMR's 2025 list | 2 | as above. These are leads to check, not findings. |
| Distinct news headlines across all pulls / matched to a site | 1,041 / 274 | union of `feed.json` by URL |
| Recurring feed error | `The Guardian NG HTTPError` in 69 of 69 news snapshots. The outlet feed has never worked. | `meta.errors` in every snapshot |
| CI "validate data sources" runs on main | 8, all success, all on 2026-10-17/18. None in the 67 days since. | `ci.yml` triggers only on push to scripts/data paths |
| Source registry | Was 2026-10-17, 22/22 reachable. Re-run on the branch 2026-12-24: 23/23 reachable, 4/4 pinned checksums MATCH. | `docs/DATA-SOURCES-REGISTRY.md`, `audit/evidence/validate_sources-*.log` |
| Fresh CI validation on the branch | run 51616659959, success, 26 s | https://github.com/Menashi-Admin/kaliabe-flare-ledger/actions/runs/51616659959 |
| Snapshot retrieval dates | FIRMS latest acquisition is in each `live_thermal.json` `meta.retrieved/latest_acquisition`. The GFMR seed was built 2026-10-16 from the June 2026 release (workbook sha256 pinned, MATCH). | registry and the freshness table on the page |

## 2. Findings that matter for the proof

1. **The proof record is invisible.** Nothing on the live site shows pull history, failures or recoveries. The news cross-check (`/api/news`) has no consumer in `web/`.
2. **Production runs code that is not in the public repo.** Three commits on the deploy machine's local `main` were never pushed: `b25d7f4` (site search), `af4b340` and `a05cae1` (deploy_web.sh). For a site whose pitch is "verify it in the public repo", this is the most important thing to fix. The branch carries them, cherry-picked as `404465e`, `8a78f25` and `0320ad2`.
3. **Validation is stale.** CI checks sources only on push, so it last ran 2026-10-18. A daily or weekly `schedule:` trigger in `ci.yml` would fix that. I can't push it from here because the token lacks workflow scope, so it is listed under D O actions.
4. **The page was built for a different goal.** The home's stated lede is "first transparent flare tracker", and 85% of its height at 1280 px is operator cards (6,085 px) plus a 200-row site table (14,532 px). There are three separate analysis products (siting, invest, KCC commodity costs), and KCC has its own fonts and nav.
5. **One feed has been broken since day one** (The Guardian NG). Either fix it or drop it, so the "sources" line stays honest.
6. **The thermal workflow has no automatic retry at the job level.** Both recoveries were manual re-runs. The pending patch at `../kaliabe-flare-ledger-retry-patch/` covers this and needs a workflow-scoped push.

## 3. Page-by-page classification (live site)

Weight = decompressed response bytes from a real Playwright render (`audit/screens/*/…-weight.json`). Screenshots at 390 and 1280 wide are in `audit/screens/before/` and `audit/screens/after/`.

| Page / section | Weight (1280) | Verdict | Reason |
|---|---|---|---|
| **/ (home), hero + stats** | 4,961 KB, 53 req, 24,358 px tall (39,116 px on mobile) | MERGE | The stats are model estimates. Keep one line on the ledger page and lead with pull history instead. |
| / Map (Leaflet + VIIRS live layer) | 1,582 KB LGA GeoJSON + 352 KB states loaded by default | KEEP on ledger, DEMOTE | The live 24h layer is direct evidence. LGA and security layers should load only when toggled (LGA 1,582 KB, states 352 KB). |
| / National exposure (penalty) | part of the 2,039 KB `/api/sites` | DEMOTE | Derived money figure. It doesn't prove the data pipeline and invites dispute. |
| / Operator compliance cards (about 6,000 px, 41 cards) | in `/api/operators` 94 KB | MERGE | Keep the league table and drop the card grid. The cards show the same operators as the table. |
| / Watchlist | n/a | KEEP (ledger) | Rising and newly detected sites are what the live checks are for. |
| / Site verdicts table (200 rows) | `/api/sites` 2,039 KB | KEEP (ledger) | Site-level evidence. Should page or lazy-load instead of pulling all 476 sites with full history. |
| data.html (Sources & licences) | 76 KB | MERGE into Data history / Sources | It overlaps the registry. Its lede says Nightfire ingest is "a stub pending an EOG account", which is true but buried. |
| methodology.html | 137 KB, 10,283 px | KEEP, trim | §1 to §6, §8 and §9 support the proof. §7 to §7b (decision layer, enrichment, siting) should go to an annex. §7c is Oracle's; leave it. |
| siting.html | 1,055 KB (932 KB API) | DEMOTE (footer, under review) | A separate product question (mini-grids). It doesn't show data history. |
| invest.html | 2,133 KB (1,986 KB API) | DEMOTE (footer). Oracle owns it; not edited. | A separate analysis. It does consume live_thermal, so it can link back to provenance. |
| kcc.html (commodity costs) | 144 KB, own fonts | CUT from this site | Unrelated to flaring. Move it to its own domain or project. |
| blog/ (1 post) | 64 to 69 KB | DEMOTE | One post. Fold the useful paragraph into the Data history intro. |
| `/kaliabe-flare-digest.csv` (585 KB static) | n/a | MERGE | Duplicates `/api/digest.csv`. Keep one. |
| Third-party: Cloudflare beacon 31 KB + Traks analytics 4 KB | every page | KEEP | Small. Noted for completeness. |

New Data history page (preview): **140 KB, 5 requests, no JS, no map.** That is about 35 times lighter than the current home.

## 4. Repo dead weight (proposed, not removed)

| Path | Bytes | Verdict | Reason |
|---|---|---|---|
| `scripts/__pycache__/*.pyc` (committed) | 8,891 | CUT | Build artefact. Add it to .gitignore. |
| `docs/BUILD-BRIEF*.md` (9 files), `docs/OPUS-*-OUTPUT.md` (4) | 69,986 B | CUT or move to `docs/archive/` | Agent build logs, not documentation. They read as process noise to a sceptic. |
| `docs/KALIABE-NEXT-SUITE-*.md`, `KALIABE-ADTC-2027-BRIEF.md`, `KALIABE-FRONTIER-RESEARCH.md`, `BUSINESS-CASE.md`, `BUILD-COST.md` | 71,438 B | MOVE to a private repo | Strategy and pricing documents in a public data repo. |
| `docs/METHODOLOGY-KCC.md`, `BUILD-BRIEF-KCC.md`, `worker/src/kcc.js`, `data/kcc-*`, `web/public/data/kcc/`, `scripts/build_route_table.py`, `kcc_reference.mjs`, `nipost_resolver.py`, `data/nipost-cache/` (31 files) | about 132 KB | MOVE out with KCC | A separate product. |
| `web/public/data/invest.json` | 2,033,756 | DEMOTE (Oracle) | The largest file in the repo. The Worker computes `/api/invest` anyway, so check whether the static copy is still needed. |
| `worker/seed.sql` | 817,275 | KEEP, regenerate | D1 seed. It can be generated in CI instead of committed. |
| `web/public/kaliabe-flare-digest.csv` | 585,310 | CUT (duplicate) | See above. |
| `scripts/fetch_layers.py` + `fetch_layers2.py` + `compact_layers.py` | about 7 KB | MERGE | Three scripts doing one pipeline. |
| `data/samples/acled_point_sample_SYNTHETIC.csv` | 697 | KEEP | Labelled synthetic and only exercises the code. Fine. |

## 5. Slim information architecture (built on the branch)

1. **Data history** (`/`): pull timeline (one square per UTC day per job, linking to the commit or run), the failures-and-recovery list with run links and error lines, the nightly sites-seen record, the GFMR cross-check table, what is checked and how (1 km match, night passes, 30-night window and its lower-bound caveat, whole-word news aliases over a 3-day window, checksum registry), per-source freshness, a day-by-day log (collapsed), and "check it yourself" commands.
2. **Ledger** (`ledger.html`): the old home, unchanged apart from the nav. It is a candidate for the trims in section 3.
3. **Method** (`methodology.html`): nav changed only.
4. **Sources** (`data.html`): nav changed only.
5. Footer: siting, invest, commodity costs and writing, marked "under review".

Honest-number rules in the build: `scripts/build_provenance.py` computes every figure from git plus `data/provenance/runs.json`. The page prints its build time, the commit it was built from and the time the run history was fetched. `provenance.json` mirrors it. Rebuild with `python3 scripts/snapshot_runs.py && python3 scripts/build_provenance.py`.

## 6. Ranked cut list (for D O approval)

1. Push the three unpushed production commits to main (or merge this branch), so the live site is reproducible from the public repo.
2. Make Data history the home. Move the map and ledger to `/ledger`.
3. Cut KCC from this site and repo (separate product, separate fonts). Move it to its own project.
4. Remove the operator card grid and keep the league table (about 6,000 px of the home).
5. Load LGA and security GeoJSON only when toggled. Page or lazy-load `/api/sites` (`/api/sites` 2,039 KB + LGA 1,582 KB + states 352 KB on first paint).
6. Move the agent build logs and the strategy/pricing docs out of the public repo (141 KB, 19 files).
7. Demote siting and invest to "analyses". Each should link to the provenance of the inputs it uses (invest: Oracle's call).
8. Merge data.html into Sources and the registry. Drop the duplicate static digest CSV.
9. Fix or drop The Guardian NG feed.
10. Delete the committed `__pycache__` and merge the three layer-fetch scripts.

**D O actions needing a workflow-scoped token:** add `schedule:` to `ci.yml` so validation runs daily or weekly, and apply the retry patch at `../kaliabe-flare-ledger-retry-patch/`. Then add a scheduled `snapshot_runs.py` + `build_provenance.py` step so the page rebuilds itself after each pull. Today it rebuilds only when someone runs the deploy.

## 7. Delivery

- Branch: `feat/provenance-slim` (no upstream set to main; pushed explicitly). Commits on top of `origin/main` `00eb1ed`:
  - `404465e`, `8a78f25`, `0320ad2`: the three unpushed production commits, cherry-picked
  - `70ff8cb`: provenance page, run snapshot, ledger move, slim nav, registry re-run
  - `c7f60b8`: mobile and readability fixes from the visual review
- Preview: https://kaliabe-flare-preview.pages.dev/ (latest deployment `95d81b4e`). Verified: 200 on `/`, `/ledger`, `/methodology`, `/data`, `/siting`, `/kcc`, `/blog/`; `x-robots-tag: noindex, nofollow` on all; `robots.txt` disallows everything; `/api/*` proxies to the Worker, so the ledger renders with live data.
- Noindex exists only in the staged upload (`scripts/deploy_preview.sh`), never in the repo, so a merge cannot noindex production.
- Before and after screenshots: `audit/screens/before/` (8 pages × 2 widths), `audit/screens/after/` (4 pages × 2 widths).

## 8. Model / provider evidence

- Orchestration: Hermes kanban worker, model `claude-opus-5-5`, provider `claude-subscription-directsdk-experimental`, from the card's `model_override` and `provider_override`.
- Image review: Claude Code CLI `claude --model opus -p` with `ANTHROPIC_API_KEY` unset (subscription sign-in), Read tool on local PNGs. Three reviews; each one self-reported `claude-opus-5-6`. The built-in `vision_analyze` tool (OpenRouter) was not used, and no OpenRouter route was used.
- The CLI warned that the subscription sign-in expires between 2026-12-31 and 2027-01-03. Run `claude auth login` before then.

## 9. Limitations

- The day status is per UTC day. Because GitHub starts scheduled runs late (median 8.3 h), "no run started this UTC day" is a scheduler artefact rather than a dropped job. The page says so and shows the gap in hours.
- Run history and the error lines come from a GitHub API snapshot taken at build time. Logs expire after 90 days, which is why the first error line is copied. The 2026-10-17 human commit `6cceb34` counts as a snapshot but not as a bot pull.
- "Seen burning" means at least one night-time VIIRS detection within 1 km. There is no cloud mask, so "not seen" does not mean idle.
- Page weight is decompressed bytes from one render on one connection, not a lab benchmark.
- The registry re-run was done from this build machine and committed on the branch. The independent CI confirmation is the branch run 51616659959. Main still shows the 2026-10-17 registry until merge.
- The ledger, methodology and other pages were not restyled or trimmed. Only the nav changed. The section 3 trims await approval.
- Copy on the existing pages still uses em dashes and the "first transparent tracker" framing. The new page doesn't, but the old pages were not rewritten.
