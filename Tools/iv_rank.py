#!/usr/bin/env python3
"""iv_rank.py — volatility context for the Trading skill (DailyReview + MorningGamePlan).

Per ticker: ATM IV30 from the Massive options snapshot (same source and chain shape as
`tradekit gex`, via `MassiveREST.option_chain`), IV Rank and IV percentile against a LOCAL history
that this tool accumulates, HV20 from Massive daily closes, and the IV/HV ratio. `--source cboe`
keeps the old CBOE delayed chain (blocked for automated access since 2026-11-21, tradekit #55).  IV Rank is reported `n/a` until the local history holds >= MIN_SESSIONS rows
for that ticker — a rank fabricated from a few days of data is worse than none.

    iv_rank.py SPY INTC XLE            # markdown table, appends today's IV30 to the history
    iv_rank.py --json SPY              # machine-readable
    iv_rank.py --no-record SPY         # read-only, do not touch the history file
    iv_rank.py --source cboe SPY       # old CBOE chain

Run with the installed tradekit-cli interpreter (tradekit >= 0.6.0 for option_chain):
    ~/.local/share/uv/tools/tradekit-cli/bin/python ~/.claude/Tools/iv_rank.py SPY ...
Install tradekit from main, never from a stale local checkout:
    uv tool install --force "git+https://github.com/davdunc/tradekit@main"

History: $IV_HISTORY_CSV or ~/.claude/LifeOS/USER/TRADING/Intelligence/iv_history.csv
Columns: date,ticker,iv30,spot,hv20
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import statistics
import sys
from pathlib import Path

try:
    from tradekit.analysis.gex import ET, GEXError, parse_occ_symbol, years_to_expiry
    from tradekit.data.cboe import CBOEError, fetch_cboe_chain
    from tradekit.data.massive_rest import MassiveError, MassiveREST
except ImportError:  # pragma: no cover
    sys.stderr.write("iv_rank.py: run with ~/.local/share/uv/tools/tradekit-cli/bin/python (tradekit >= 0.6.0 not importable)\n")
    sys.exit(3)

MIN_SESSIONS = 20
LOOKBACK = 252
TARGET_DAYS = 30
CHAIN_DAYS = 50  # option_chain horizon: must bracket TARGET_DAYS with at least one later expiry
SOURCES = ("massive", "cboe")
_client: MassiveREST | None = None


def massive() -> MassiveREST:
    global _client
    if _client is None:
        _client = MassiveREST(app="iv_rank")  # tradekit's shared 10 req/s limiter
    return _client


def fetch_chain(ticker: str, source: str, now: dt.datetime) -> dict:
    """Chain in the shape {current_price, options: [{option, open_interest, iv}]}."""
    if source == "cboe":
        return fetch_cboe_chain(ticker)
    return massive().option_chain(ticker, expiration_lte=now.date() + dt.timedelta(days=CHAIN_DAYS))
HISTORY = Path(os.environ.get("IV_HISTORY_CSV") or Path.home() / ".claude/LifeOS/USER/TRADING/Intelligence/iv_history.csv")


def atm_iv_by_expiry(data: dict, now: dt.datetime) -> dict[dt.date, float]:
    """Mean of ATM call and put IV per expiry (closest strike to spot, both sides if present)."""
    spot = float(data["current_price"])
    by_exp: dict[dt.date, dict[float, dict[str, float]]] = {}
    for option in data.get("options", []):
        sym = option.get("option", "")
        if len(sym) < 15:
            continue
        try:
            exp, cp, strike = parse_occ_symbol(sym)
            iv = float(option.get("iv", 0) or 0)
        except (ValueError, IndexError, TypeError):
            continue
        if iv <= 0 or strike <= 0 or exp < now.date():
            continue
        by_exp.setdefault(exp, {}).setdefault(strike, {})[cp] = iv
    out: dict[dt.date, float] = {}
    for exp, strikes in by_exp.items():
        k = min(strikes, key=lambda s: abs(s - spot))
        ivs = list(strikes[k].values())
        if ivs:
            out[exp] = sum(ivs) / len(ivs)
    return out


def iv30(data: dict, now: dt.datetime) -> tuple[float, str]:
    """Constant-30-day ATM IV by linear interpolation in total variance across the two
    bracketing expiries. Falls back to the nearest expiry if only one side exists."""
    curve = atm_iv_by_expiry(data, now)
    if not curve:
        raise GEXError("no ATM IV available")
    pts = []
    for exp, iv in sorted(curve.items()):
        t = years_to_expiry(exp, now)
        if t and t > 0:
            pts.append((t * 365.0, iv))
    if not pts:
        raise GEXError("no forward expiries")
    below = [p for p in pts if p[0] <= TARGET_DAYS]
    above = [p for p in pts if p[0] >= TARGET_DAYS]
    if below and above:
        (d1, v1), (d2, v2) = below[-1], above[0]
        if abs(d2 - d1) < 1e-9:
            return v1, f"{d1:.0f}d"
        w = (TARGET_DAYS - d1) / (d2 - d1)
        var = (v1 * v1 * d1) * (1 - w) + (v2 * v2 * d2) * w
        return math.sqrt(var / TARGET_DAYS), f"{d1:.0f}d/{d2:.0f}d"
    d, v = min(pts, key=lambda p: abs(p[0] - TARGET_DAYS))
    return v, f"nearest {d:.0f}d"


def hv20(ticker: str, now: dt.datetime) -> float | None:
    """20-day close-to-close realized vol, annualized, from Massive daily bars (prior sessions only).
    None if the download fails or history is short; never a fake number."""
    try:
        bars = massive().daily_bars(ticker, now.date() - dt.timedelta(days=60), now.date() - dt.timedelta(days=1))
        closes = [float(c) for c in bars["close"].tolist() if c and not math.isnan(float(c))]
        if len(closes) < 22:
            return None
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 20, len(closes))]
        return statistics.pstdev(rets) * math.sqrt(252)
    except Exception:  # noqa: BLE001 — any failure means "no HV", never a fake number
        return None


def load_history() -> list[dict]:
    if not HISTORY.exists():
        return []
    with HISTORY.open() as fh:
        return list(csv.DictReader(fh))


def record(rows: list[dict], today: str, ticker: str, iv: float, spot: float, hv: float | None) -> None:
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    kept = [r for r in rows if not (r["date"] == today and r["ticker"] == ticker)]
    kept.append({"date": today, "ticker": ticker, "iv30": f"{iv:.6f}", "spot": f"{spot:.4f}", "hv20": "" if hv is None else f"{hv:.6f}"})
    kept.sort(key=lambda r: (r["date"], r["ticker"]))
    with HISTORY.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["date", "ticker", "iv30", "spot", "hv20"])
        w.writeheader()
        w.writerows(kept)


def rank(rows: list[dict], ticker: str, iv: float, today: str) -> tuple[float | None, float | None, int]:
    series = [float(r["iv30"]) for r in rows if r["ticker"] == ticker and r["date"] != today][-LOOKBACK:]
    n = len(series)
    if n < MIN_SESSIONS:
        return None, None, n
    lo, hi = min(series), max(series)
    ivr = None if hi - lo < 1e-9 else (iv - lo) / (hi - lo) * 100
    pct = sum(1 for s in series if s < iv) / n * 100
    return ivr, pct, n


def one(ticker: str, now: dt.datetime, rows: list[dict], do_record: bool, source: str = "massive") -> dict:
    data = fetch_chain(ticker, source, now)
    if data.get("current_price") is None:
        raise GEXError("no spot price in the chain")
    spot = float(data["current_price"])
    iv, tenor = iv30(data, now)
    hv = hv20(ticker, now)
    today = now.date().isoformat()
    ivr, pct, n = rank(rows, ticker, iv, today)
    if do_record:
        record(rows, today, ticker, iv, spot, hv)
        rows[:] = load_history()
    return {
        "ticker": ticker.upper(), "spot": spot, "iv30": iv, "tenor": tenor,
        "iv_rank": ivr, "iv_percentile": pct, "history_sessions": n,
        "hv20": hv, "iv_hv": (iv / hv) if hv else None, "source": source,
    }


def read(r: dict) -> str:
    if r["iv_rank"] is not None:
        if r["iv_rank"] >= 50:
            return "HIGH IVR — sell premium / expect wider ranges; stops off ATR, not price"
        if r["iv_rank"] <= 20:
            return "LOW IVR — cheap options, breakouts need volume; expansion risk both ways"
        return "MID IVR"
    if r["iv_hv"]:
        if r["iv_hv"] >= 1.3:
            return f"IVR n/a ({r['history_sessions']} sess) · IV rich vs realized ({r['iv_hv']:.2f}x) — market braced"
        if r["iv_hv"] <= 0.8:
            return f"IVR n/a ({r['history_sessions']} sess) · IV cheap vs realized ({r['iv_hv']:.2f}x) — complacent"
        return f"IVR n/a ({r['history_sessions']} sess) · IV≈HV ({r['iv_hv']:.2f}x)"
    return f"IVR n/a ({r['history_sessions']} sess) · no HV"


def fmt_pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--source", choices=SOURCES, default="massive")
    a = ap.parse_args()
    now = dt.datetime.now(ET)
    rows = load_history()
    out, errs = [], []
    for t in a.tickers:
        try:
            out.append(one(t, now, rows, not a.no_record, a.source))
        except (GEXError, MassiveError, CBOEError) as exc:
            errs.append({"ticker": t.upper(), "error": str(exc)})
    if a.json:
        print(json.dumps({"asof": now.isoformat(), "source": a.source, "min_sessions": MIN_SESSIONS, "history": str(HISTORY), "rows": out, "errors": errs}, indent=2))
        return 0 if out else 2
    print(f"### 📈 Volatility context — {now:%Y-%m-%d %H:%M} ET · {'Massive options snapshot' if a.source == 'massive' else 'CBOE delayed chain'} · history {HISTORY.name} (IVR needs ≥{MIN_SESSIONS} sessions)\n")
    print("| Ticker | Spot | IV30 | IVR | IV%ile | HV20 | IV/HV | Read |")
    print("|---|---:|---:|---:|---:|---:|---:|---|")
    for r in out:
        hv = "n/a" if r["hv20"] is None else f"{r['hv20']*100:.1f}%"
        ivhv = "n/a" if r["iv_hv"] is None else f"{r['iv_hv']:.2f}"
        print(f"| {r['ticker']} | {r['spot']:.2f} | {r['iv30']*100:.1f}% ({r['tenor']}) | {fmt_pct(r['iv_rank'])} | {fmt_pct(r['iv_percentile'])} | {hv} | {ivhv} | {read(r)} |")
    for e in errs:
        print(f"| {e['ticker']} | — | UNAVAILABLE | | | | | {e['error']} |")
    return 0 if out else 2


if __name__ == "__main__":
    sys.exit(main())
