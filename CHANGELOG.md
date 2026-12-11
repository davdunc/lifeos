# Changelog

Every change to this repo ships as a numbered release, so each node can report exactly what it runs
(`Tools/lifeos_release.py status`) and drift is visible. The `githooks/pre-commit` gate enforces it:
a commit that changes any file must bump `VERSION`, add an entry here, and carry a fresh `MANIFEST.sha256`.

**Versioning (semver):**
- **MAJOR:** a change a node must act on manually (new private file, settings layout, removed component).
- **MINOR:** a new component, tool, or workflow behavior.
- **PATCH:** fixes and wording.

**Tags:** `vX.Y.Z` on the release commit. **Node stamp:** `~/.claude/LifeOS/LOCAL_RELEASE.json`, written by
`lifeos_release.py install <component>`.

## [1.7.0] — 2026-12-10
### Added
- **`skills/open-source-management`: the `/open-source-management` skill the LifeOS spinner tip
  promised.** A read-only digest of the GitHub work you own. It finds owners from the
  authenticated `gh` user and their orgs, and reports:
  - your PRs with failing checks or changes requested;
  - reviews requested from you;
  - new issues and PRs from others;
  - failing default-branch CI on repos pushed within 30 days;
  - your PRs waiting on others;
  - new upstream releases (GitHub releases and PyPI).

  Watch lists live in the private
  `~/.claude/LifeOS/USER/SKILLCUSTOMIZATIONS/open-source-management/config.json`, so the skill holds
  no personal data. Orgs that block the token appear under "Notes" rather than silently dropping out.
  Install it with `Tools/lifeos_release.py install open-source-management`. Tests:
  `skills/open-source-management/Tools/osm_digest_test.py`.

## [1.6.0] — 2026-12-03
### Changed
- **`skills/Trading/Workflows/MorningGamePlan.md` reconciled.** daslaptop's local copy and the repo
  had drifted about 146 lines apart. The merged file keeps both sides:
  - from daslaptop: ET everywhere (Kestrel D-20), game plan routed to #watchlist not #general,
    DAS install root `x64-NEW`, the Market Vision HARD RULE (D-18/D-19/D-23/D-24), and Phase 8b
    Kestrel Levels Pine;
  - from the repo: the `tradekit cards` note (PR #12), the Slow Day Protocol HARD RULE, the slow-day
    bullet, the Phase 2 slow-day route, and the Phase 5 `WAIT` entry.
### Added
- **SPEC-007 (operator-approved 2026-12-03): the node that posts the morning start beacon is the
  trading node.** DAS-dependent jobs on other nodes hand off instead of reporting data results.
  First pieces, newly tracked here:
  - `Tools/das-eod-export.sh`: when DAS isn't running on this node, it posts a handoff to the
    trading node rather than "export FAILED".
  - `Tools/market_vision.py`: an all-legs-empty DAS read is labelled "DAS not connected on this
    node", not "DAS had no price" (the 12-02 false close-check line).
  - `Tools/das_eod_export.ps1`: Trade > Reports now tries the menu command id first
    (`DX.MenuCmd`), then the old fixed-pixel click. Fixes the 12-01 "Reports dialog did not open"
    failure. The interop compiles; it hasn't been tested against a live DAS yet. Account IDs are
    redacted (`<SIM_ACCOUNT>`, `<LIVE_ACCOUNT>`), and so is the default trade-review path; nodes set `-Accounts` and `TRADE_REVIEW_PATH`.
- Node action: none required. Nodes running the EOD export pass their own `-Accounts`.

## [1.5.0] — 2026-12-01
### Added
- **SIM lane** in stock selection. The LIVE filters (R-viability under 10 shares, the >$400 price
  cap, and the RulesOfEngagement ban list) no longer delete a mover from the board. A name that
  fails LIVE but buys at least 10 shares at SIM R goes on a separate SIM lane: at most 3 names,
  each with a pre-written ticket, never traded LIVE. Banned names show reinstatement progress from
  the node-private `LifeOS/USER/TRADING/Reinstatement.md`. Only planned SIM-lane trades count,
  and an unplanned trade on that name resets its count.
  - `Tools/sizing_column.py`: new `SIM-LANE` / `SIM-LANE (banned LIVE)` verdicts. The ban list
    is parsed from `skills/Trading/RulesOfEngagement.md` (`### Banned` tables). If that file is
    missing, the ban set is empty and names are judged on shares alone. `UNTRADEABLE` now means
    untradeable in both accounts, and SIM-LANE names don't set exit 1.
  - `skills/Trading/Workflows/MorningGamePlan.md`: new "SIM lane" section after the R-viability
    gate. The >$400 cap is now LIVE-only.
- Why: on 2026-12-01 the day's biggest mover (AMD, a 09:44 Down Through Open worth about 3.3R) was
  removed by the ban list and the price cap before planning. It was then traded unplanned midday.
- Node action: none required. To use reinstatement progress, create `Reinstatement.md` locally.

## [1.4.0] — 2026-12-01
### Changed
- `Tools/iv_rank.py` (newly tracked here): IV30 comes from Massive's options snapshot via tradekit's
  `MassiveREST.option_chain()`, the same source as `tradekit gex`. CBOE has returned 403 since 11-21.
  HV20 now comes from Massive daily bars, not yfinance. `--source cboe` keeps the old path, and a
  `CBOEError` prints UNAVAILABLE instead of a traceback. Imports follow tradekit 0.7.0 (`data.cboe`).
  It needs tradekit >= 0.6.0.
- `skills/Trading/Workflows/MorningGamePlan.md`: `iv_rank.py` runs under
  `~/.local/share/uv/tools/tradekit-cli/bin/python`, and the source note names Massive.
- ADR 0009: options data comes from Massive; tradekit installs from main, never a stale checkout.
### Node action
- `uv tool install --force "git+https://github.com/davdunc/tradekit@main"`. If `uv tool list` still
  shows a `tradekit` v0.3.x tool next to `tradekit-cli`, remove it with `uv tool uninstall tradekit`
  and reinstall `tradekit-cli`. The uninstall also removes the shared `tradekit` executable.

## [1.3.0] — 2026-11-12
### Cherry-picked from upstream LifeOS 8.761.0 (`fb9aef4`, USMetrics → USStats)
- `UpdateSubstrateMetrics.ts`: a display-only `scale` divisor for FRED series reported in a smaller unit
  than they print. Affects RSAFS, ICSA, CCSA, TOTALSL, BOPGSTB, BOPGEXP, BOPGIMP, GFDEBTN (1e6), and POPTHM.
  Before: claims printed as "189,000K", debt as "$39462398.000T", and the trade balance as "$-105047.0B".
  The raw CSV `value` is unchanged.
- `GenerateAnalysis.ts`:
  - ICSA formats as a count of claims ("189K", was "189.0M").
  - HTTP and empty-series errors are logged.
  - A **Metrics Not Fetched** section lists failed series.
  - Stops when no FRED key is set, and refuses to write an empty report.
- `FetchFredSeries.ts`:
  - Unit metadata fixed: TOTALSL is in millions; FGEXPND and FGRECPT are in billions.
  - Non-finite values are dropped.
### Added (fork-only)
- `GenerateAnalysis.ts`: when exactly one period is missing at a trend's start, the start value is
  interpolated by time, and the cell renders with **≈**. Example: BLS never published October 2025, so CPI
  and UNRATE 1Y were blank. Two or more missing periods still give "—".
- `UpdateSubstrateMetrics.ts`: EXHOSLUSM495S gets `scale: 1e3`. FRED reports it in units; it used to print
  "3,990,000K". Upstream lacks this.
- `GenerateAnalysis.test.ts` is added to the repo: 16 tests, including the single-gap interpolation cases.
- ADR 0008: cherry-pick upstream corrections on every upstream release.
### Skipped from 8.761.0 (structural; ADR 0008)
- USMetrics → USStats rename, `UsStatsConfig.ts`, the `LIFEOS/TOOLS/Paths.ts` dependency, `Intents/` layout,
  the new data directory, config-file key loading (this fork keeps ADR 0007), and the testability
  dependency injection in `FetchFredSeries`.

## [1.2.0] — 2026-10-20
### Added
- **SlowDayChecklist workflow** (`skills/Trading/Workflows/SlowDayChecklist.md`): Roberto's
  five-check prioritization protocol for quiet sessions — Big Picture → Sector ETFs →
  Catalysts → Elevated premarket volume → Relative strength/weakness — usable premarket and
  as a mid-session reset. A slow day is not automatically a no-trade day; the checklist
  re-scopes the existing seven-section game plan (five-check summary under MACRO,
  candidates under WATCHLIST, C-size/RVOL guidance inside the 3-bullet RULES cap) and never
  adds sections. C-size risk comes from the approved R-CONFIG definition; RVOL 1.5+ /
  ≤0.8 caution is Roberto's attributed guidance, not a validated automated gate.
- **MorningGamePlan: Slow Day Protocol hard rule** — phase hooks in Phase 2 (slow-day
  discovery route when the gapper/catalyst screen comes up empty), Phase 5 (`WAIT —
  scanning for relative strength/weakness` is a valid thesis entry), and Phase 6 (ordered
  five-check summary in the output). Also corrected the stale claim that `tradekit cards *`
  does not exist: the reporting layer shipped with PR #12 (`tradekit cards gameplan
  --format dw` renders the stored GAMEPLAN record).

## [1.1.1] — 2026-10-14
### Changed
- **USMetrics key loading now follows upstream's secrets rule** (ADR 0007, superseding 0003):
  - each tool reads `process.env`, then falls back to `~/.claude/.env` with its own small parser;
  - `skills/USMetrics/Tools/loadEnv.ts` is removed, along with its extra paths and comment stripping.

## [1.1.0] — 2026-10-14
### Added
- **Architecture Decision Records** in `docs/adr/` (tradekit format), with an index:
  - 0001: record architecture decisions
  - 0002: secrets stay in `.env`; no vault yet (options priced)
  - 0003: tools load keys from `.env` (notes the open divergence from upstream's no-shared-helper rule)
  - 0004: containment adoption
  - 0005: versioned releases and node stamps
  - 0006: setup changes are fork-only

### Changed
- `lifeos_release.py status`: `docs/` is REPO-ONLY.
- `lifeos_release.py manifest`: also covers new, not-yet-staged files (outside `.gitignore`). Before this, running `manifest` before `git add` left new files out, and the pre-commit gate rejected the commit.

## [1.0.1] — 2026-10-14
### Fixed
- `lifeos_release.py status`: a file is REDACTED only when it differs from the node copy **and** carries a placeholder. Files that merely mention `<LIVE_ACCOUNT>` (the policy doc, the checker, this tool) now report MATCH.
- `lifeos_release.py status`: `githooks/` is REPO-ONLY, and `systemd/user/*` is compared against `~/.config/systemd/user/` instead of being reported MISSING under `~/.claude`.

## [1.0.0] — 2026-10-14
First versioned release. Everything before this commit is the unversioned history below.

### Added
- **Containment** (component `containment`): a port of upstream LifeOS containment to this install's layout.
  - `hooks/lib/containment-zones.ts`: the zone inventory.
  - `hooks/SystemFileGuard.hook.ts` + `hooks/lib/system-file-guard-core.ts` + `hooks/lib/hook-input.ts`: a PreToolUse Write/Edit guard.
  - `Tools/containment_check.ts`: the publish gate (`--staged`) and tree audit (`--audit`).
  - `LifeOS/CONTAINMENT.md`: the policy.
  - **Each node must create its own `LifeOS/USER/SECURITY/DENY_LIST.txt`.** It's private and never in this repo.
- **Release tooling:** `Tools/lifeos_release.py` (`version`, `manifest`, `install`, `status`, `precommit`); `VERSION`; `MANIFEST.sha256`; a versioned `githooks/pre-commit` (enable it with `git config core.hooksPath githooks`).

### Changed
- `.gitignore`: ignores `LifeOS/USER/`, `LifeOS/MEMORY/`, and `.env.*` (keeps `.env.example`).

### Unversioned history (before 1.0.0)
- `cf33526` SystemFileGuard: local deny-message wording
- `0083adb` Containment adoption (first cut)
- `4ccccd0` USMetrics: tools load FRED/EIA keys from the LifeOS `.env`
- `eeacde7`, `1ce40a7` MorningGamePlan: the regime comes from `tradekit regime --json`, and its section leads with the glance
- `29ba1f0` api-403 issue workflow, Massive-first source order, wired Massive tools
- Earlier: repo rename (PAI → LifeOS), gib-page-refresh and usmetrics-notion-refresh Lambdas, the initial scrubbed framework
