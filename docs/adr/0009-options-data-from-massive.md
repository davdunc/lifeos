# ADR 0009 — Options data (IV, GEX) comes from Massive; tradekit installs from main

**Status:** accepted · **Date:** 2026-12-01

## Context

CBOE's delayed-quotes feed has returned HTTP 403 to automated clients since 2026-11-21 (tradekit #55).
`tradekit gex` moved to Massive's options snapshot in tradekit 0.6.0 (PR #57), but `Tools/iv_rank.py`
still read only CBOE. So every game plan from 11-21 on printed IV as UNAVAILABLE.

On 2026-12-01 GEX also showed UNAVAILABLE, even though #57 had shipped. Reinstalling tradekit from a local
checkout (`uv tool install ~/src/tradekit`) had installed a branch from before #57. The package is
`tradekit-cli` on main, so that install also left a second, stale `tradekit` uv tool alongside it.

## Decision

The operator said: "Port the IV."

- `iv_rank.py` reads its chain through tradekit's `MassiveREST.option_chain()`, the same source and chain
  shape as `tradekit gex`. HV20 comes from Massive daily bars instead of yfinance (Massive first).
  `--source cboe` keeps the old path, and its failure is reported as UNAVAILABLE.
- `iv_rank.py` runs under the installed tool's interpreter
  (`~/.local/share/uv/tools/tradekit-cli/bin/python`), not a checkout's `.venv`.
- tradekit is installed from main: `uv tool install --force "git+https://github.com/davdunc/tradekit@main"`.
  A node never installs from a working tree unless that tree is an up-to-date main.

## Consequences

- IV and GEX share one source and one rate limiter, tradekit's 10 req/s cap.
- `iv_history.csv` mixes CBOE IV30 (before 11-21) and Massive IV30 (from 12-01). Both are ATM IV30 from
  delayed chains, but they are different vendors. Read IV Rank in the first weeks with that in mind.
- The IV fetch costs one paged snapshot per ticker, about 50 days of expiries. SPY was ~15 s for 3 tickers.
