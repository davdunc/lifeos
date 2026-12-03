#!/usr/bin/env python3
"""Market Vision snapshot (Kestrel D-18): breadth + tone from the full Massive stocks snapshot.

Usage:  market_vision.py [--session|--premarket] [--json] [--no-log]

- Universe: NYSE + Nasdaq common stocks (reference list cached per day). Price ≥ $1, and a
  name must have traded today.
- VOLD and A/D use the change vs the prior close, the same basis as NYSE UVOL/DVOL and ADD.
- The ETF filter (tone) uses the change vs today's open in session mode, and vs the prior
  close premarket.
- Logs one JSON line per run to ~/.claude/LifeOS/USER/TRADING/Vision/vision-log.jsonl.
- Live prices only (Massive real-time stocks). No delayed source (INTENTS rule 8).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path.home() / "Projects/kestrel/src"))
from kestrel.vision import OFFENSE, DEFENSE, RATIO_PAIRS, Row, ad_ratio, box, ma200, minute_breadth, od_line, ratio, read, vold_ratio  # noqa: E402

ET = ZoneInfo("America/New_York")
CACHE = Path.home() / ".cache/kestrel"
LOG = Path.home() / ".claude/LifeOS/USER/TRADING/Vision/vision-log.jsonl"
TONE = list(OFFENSE) + list(DEFENSE) + ["MAGS", "VTI", "SPY", "QQQ", "IWM", "TLT", "UUP", "IBIT"]


def key() -> str:
    k = os.environ.get("POLYGON_API_KEY")
    if k:
        return k
    for line in (Path.home() / ".claude/.env").read_text().splitlines():
        m = re.match(r"^POLYGON_API_KEY=(.*)$", line.strip())
        if m:
            return m[1].strip().strip('"').strip("'")
    sys.exit("POLYGON_API_KEY missing")


def get(url: str) -> dict:
    sep = "&" if "?" in url else "?"
    with urllib.request.urlopen(f"{url}{sep}apiKey={key()}", timeout=60) as r:
        return json.load(r)


def universe(today: str) -> set[str]:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"cs_universe_{today}.json"
    if f.exists():
        return set(json.loads(f.read_text()))
    out: set[str] = set()
    for ex in ("XNYS", "XNAS"):
        url = f"https://api.polygon.io/v3/reference/tickers?market=stocks&type=CS&active=true&exchange={ex}&limit=1000"
        while url:
            d = get(url)
            out |= {t["ticker"] for t in d.get("results", [])}
            url = d.get("next_url")
    f.write_text(json.dumps(sorted(out)))
    return out


BOX_SYMBOLS = ("SPY", "QQQ")


def atr14(sym: str, today: str) -> float | None:
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=40)).isoformat()
    end = (dt.date.fromisoformat(today) - dt.timedelta(days=1)).isoformat()
    d = get(f"https://api.polygon.io/v2/aggs/ticker/{sym}/range/1/day/{start}/{end}?adjusted=true&sort=asc").get("results") or []
    tr = [max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])) for a, b in zip(d, d[1:])]
    return sum(tr[-14:]) / 14 if len(tr) >= 14 else None


def session_bars(sym: str, today: str, now: dt.datetime) -> list[tuple[float, float]]:
    """Completed RTH 1-min (high, low) bars before `now`, live Massive aggregates. The forming bar is dropped."""
    r = get(f"https://api.polygon.io/v2/aggs/ticker/{sym}/range/1/minute/{today}/{today}?adjusted=true&sort=asc&limit=50000").get("results") or []
    out = []
    for b in r:
        ts = dt.datetime.fromtimestamp(b["t"] / 1000, tz=dt.timezone.utc).astimezone(ET)
        if dt.time(9, 30) <= ts.time() < dt.time(16, 0) and ts < now:
            out.append((b["h"], b["l"]))
    return out[:-1]


def box_reads(now: dt.datetime) -> dict:
    """D-19 four-box per index. UNAVAILABLE when bars or ATR are missing (I-30)."""
    today = now.strftime("%Y-%m-%d")
    mins = (now - now.replace(hour=9, minute=30, second=0, microsecond=0)).total_seconds() / 60
    out = {}
    for s in BOX_SYMBOLS:
        try:
            out[s] = box(session_bars(s, today, now), atr14(s, today), mins)
        except Exception as e:  # network or schema: the box is UNAVAILABLE, never guessed
            print(f"box {s}: UNAVAILABLE ({type(e).__name__})", file=sys.stderr)
            out[s] = box([], None, mins)
    return out


def wait_for_bars(need: int, limit_s: float = 1200) -> int:
    """Hold a scheduled check until SPY has `need` completed session bars.

    Massive minute aggregates answer status DELAYED and run about 15 minutes behind (measured
    2026-11-24: 15.3 min). At 09:45 ET the feed holds no completed regular-session bar, so the
    open check logged UNAVAILABLE on every session from 11-18 to 11-23 (DAS-hotkeys issue 2).
    Polls with a growing wait, never faster; gives up after `limit_s` and lets the box read
    UNAVAILABLE as before. Returns the bar count last seen."""
    delay, t0, n = 120.0, time.monotonic(), 0
    while True:
        now = dt.datetime.now(ET)
        try:
            n = len(session_bars("SPY", now.strftime("%Y-%m-%d"), now))
        except Exception as e:
            print(f"wait_for_bars: {type(e).__name__}", file=sys.stderr)
            n = 0
        if n >= need or time.monotonic() - t0 + delay > limit_s:
            return n
        print(f"wait_for_bars: {n} of {need} session bars at {now:%H:%M}; next look in {delay:.0f}s", file=sys.stderr)
        time.sleep(delay)
        delay = min(delay + 60, 300)


MA200_SYMBOLS = ("SPY", "QQQ", "SMH")


def ma200_reads(today: str, last: dict[str, float]) -> list:
    """D-23 200-day context (I-36): completed daily closes before today, live last compared."""
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=330)).isoformat()
    end = (dt.date.fromisoformat(today) - dt.timedelta(days=1)).isoformat()
    out = []
    for s in MA200_SYMBOLS:
        try:
            d = get(f"https://api.polygon.io/v2/aggs/ticker/{s}/range/1/day/{start}/{end}?adjusted=true&sort=asc&limit=500").get("results") or []
            out.append(ma200(s, [b["c"] for b in d], last.get(s)))
        except Exception as e:  # network or schema: UNAVAILABLE, never a shorter average
            print(f"200-day {s}: UNAVAILABLE ({type(e).__name__})", file=sys.stderr)
            out.append(ma200(s, []))
    return out


RATIO_SYMBOLS = sorted({s for p in RATIO_PAIRS for s in p})
DAS_QUOTE = Path.home() / ".claude/Tools/das_quote.py"


def das_last(symbols: list[str], seconds: float = 5.0) -> dict[str, tuple[float, str]]:
    """Live price from the DAS CMD API (WATCH login, read-only): last print, else the bid/ask
    midpoint when both sides are quoted (thin premarket ETFs like SHY). Neither → absent."""
    import subprocess
    try:
        out = subprocess.run([sys.executable, str(DAS_QUOTE), *symbols, "--seconds", str(seconds)],
                             capture_output=True, text=True, timeout=seconds + 20).stdout
    except Exception as e:
        print(f"ratios: DAS quotes UNAVAILABLE ({type(e).__name__})", file=sys.stderr)
        return {}
    def num(x: str) -> float:
        try:
            return float(x)
        except ValueError:
            return 0.0

    got: dict[str, tuple[float, str]] = {}
    for m in re.finditer(r"^(\S+): last (\S+)\s+bid (\S+) x\S*\s+ask (\S+)", out, re.M):
        last, bid, ask = num(m.group(2)), num(m.group(3)), num(m.group(4))
        if last > 0:
            got[m.group(1)] = (last, "das")
        elif bid > 0 and ask >= bid:
            got[m.group(1)] = ((bid + ask) / 2, "das-mid")
    return got


def ratio_reads(today: str, snap_last: dict[str, float]) -> tuple[list, dict[str, str]]:
    """D-24 ratio grid (I-37): completed daily closes before today; live from DAS, else Massive."""
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=60)).isoformat()
    end = (dt.date.fromisoformat(today) - dt.timedelta(days=1)).isoformat()
    das = das_last(RATIO_SYMBOLS, seconds=8.0)
    live, src = {}, {}
    for s in RATIO_SYMBOLS:
        if s in das:
            live[s], src[s] = das[s]
        elif snap_last.get(s):
            live[s], src[s] = snap_last[s], "massive-delayed"  # ~15 min on this plan (DataSources)
        else:
            src[s] = "UNAVAILABLE"
    closes: dict[str, list[float]] = {}
    for s in RATIO_SYMBOLS:
        try:
            d = get(f"https://api.polygon.io/v2/aggs/ticker/{s}/range/1/day/{start}/{end}?adjusted=true&sort=asc").get("results") or []
            closes[s] = [b["c"] for b in d]
        except Exception as e:  # network or schema: that pair reads UNAVAILABLE
            print(f"ratios {s}: closes UNAVAILABLE ({type(e).__name__})", file=sys.stderr)
            closes[s] = []
    return [ratio(a, b, closes[a], closes[b], live.get(a), live.get(b)) for a, b in RATIO_PAIRS], src


DISCORD_POST = Path.home() / ".claude/Tools/discord_post.py"
CHECK_TIME = {"open": "09:45", "midday": "12:00", "close": "15:45"}


def post_discord(text: str) -> bool:
    """Post to Discord #general (discord_post.py default webhook, DISCORD_GAMEPLAN_WEBHOOK)."""
    import subprocess
    r = subprocess.run([sys.executable, str(DISCORD_POST)], input=text, text=True,
                       capture_output=True, timeout=60)
    return r.returncode == 0


def discord_text(now: dt.datetime, check: str | None, v, boxes: dict, flags: list[str]) -> str:
    """Compact public read: market data only (no account, size or P&L content)."""
    label = f"{check} check" if check else ("premarket" if not boxes else "session")
    lines = [f"**🔭 Market Vision — {now:%H:%M} ET · {label}**",
             f"Verdict **{v.verdict}**: {v.read}"]
    for k, b in boxes.items():
        lines.append(f"Box {k} **{b.box}**: {b.detail()}")
    if boxes.get("SPY"):
        rule = {"LSLW": "chop: no breakout/breakdown/ORB entries; FL stands down",
                "HSLW": "trend up: no continuation shorts; FL long only",
                "LSHW": "trend down: no continuation longs; FL short only",
                "HSHW": "two-way: full playbook",
                "UNAVAILABLE": "no box read: triggers only"}[boxes["SPY"].box]
        lines.append(f"→ {rule}")
    if v.ma200:
        lines.append(v.ma200)
    if v.ratios:
        lines.append(v.ratios)
    lines += [f"⚠️ {f}" for f in flags]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--premarket", action="store_true", help="tone vs prior close (default before 09:30 ET)")
    ap.add_argument("--session", action="store_true", help="tone vs today's open")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--check", choices=["open", "midday", "close"], help="scheduled D-19 box check label")
    ap.add_argument("--discord", action="store_true", help="also post the read to Discord #general")
    ap.add_argument("--min-bars", type=int, default=8, help="completed SPY session bars a scheduled check waits for")
    a = ap.parse_args()
    now = dt.datetime.now(ET)
    pre = a.premarket or (not a.session and now.time() < dt.time(9, 30))
    if a.check and not pre and dt.time(9, 30) <= now.time() < dt.time(16, 0):
        wait_for_bars(a.min_bars)
        now = dt.datetime.now(ET)
    snap = get("https://api.polygon.io/v2/snapshot/locale/us/markets/stocks/tickers")["tickers"]
    uni = universe(now.strftime("%Y-%m-%d"))
    rows: list[Row] = []
    tone: dict[str, float] = {}
    spy_gap = None
    last_px: dict[str, float] = {}
    for t in snap:
        tk, day, mn, prev = t["ticker"], t.get("day") or {}, t.get("min") or {}, t.get("prevDay") or {}
        last = mn.get("c") or day.get("c") or 0
        pc = prev.get("c") or 0
        if (tk in MA200_SYMBOLS or tk in RATIO_SYMBOLS) and last:
            last_px[tk] = last
        if tk in TONE and last and pc:
            base = pc if pre or not day.get("o") else day["o"]
            tone[tk] = (last / base - 1) * 100
            if tk == "SPY":
                spy_gap = ((day.get("o") or last) / pc - 1) * 100
        if tk not in uni or not last or not pc or last < 1:
            continue
        vol = int(day.get("v") or mn.get("av") or 0)
        if vol <= 0:
            continue
        rows.append(Row(tk, (last / pc - 1) * 100, vol, (mn.get("c") or 0) - (mn.get("o") or 0)))
    lead = (tone["MAGS"] - tone["VTI"]) if "MAGS" in tone and "VTI" in tone else None
    boxes = {} if pre else box_reads(now)
    spy_box = boxes.get("SPY")
    trend200 = ma200_reads(now.strftime("%Y-%m-%d"), last_px)
    grid, grid_src = ratio_reads(now.strftime("%Y-%m-%d"), last_px)
    v = read(vold_ratio(rows), ad_ratio(rows), od_line(tone), lead, minute_breadth(rows), spy_gap,
             box_read=spy_box, ma200_reads=trend200, ratio_reads=grid)
    box_flags = []
    delayed = sorted(s for s, x in grid_src.items() if x == "massive-delayed")
    if delayed:
        # SPEC-007 (2026-12-03): an empty DAS read on a node that isn't trading today means
        # "DAS not connected here", not "no price". Only say "no DAS quote" when DAS answered for
        # other legs, i.e. it is connected and genuinely lacked these symbols.
        why = ("DAS not connected on this node; check today's trading-node beacon"
               if len(delayed) == len(grid_src) else "no DAS quote for these legs")
        box_flags.append(f"ratio grid legs from Massive, ~15 min delayed ({why}): {', '.join(delayed)}")
    if spy_box and boxes.get("QQQ") and spy_box.box != boxes["QQQ"].box:
        box_flags.append(f"SPY {spy_box.box} vs QQQ {boxes['QQQ'].box}: index boxes disagree")
    rec = {
        "ts": now.isoformat(timespec="seconds"), "mode": "premarket" if pre else "session",
        "names": len(rows), "verdict": v.verdict, "vold": v.vold, "ad": v.ad, "od": v.od,
        "mags_vti": lead, "minute_breadth_proxy": v.minute_breadth, "spy_gap_pct": spy_gap,
        "check": a.check, "box": spy_box.box if spy_box else None,
        "box_detail": {k: {"box": b.box, "detail": b.detail()} for k, b in boxes.items()} or None,
        "ma200": {t.sym: {"price": t.price, "ma": t.ma and round(t.ma, 2), "pct": t.pct and round(t.pct, 2),
                          "side": t.side, "slope": t.slope} for t in trend200},
        "ratios": {r.name: {"now": r.now and round(r.now, 5), "d1": r.d1 and round(r.d1, 2),
                            "vs_ma": r.vs_ma and round(r.vs_ma, 2), "side": r.side, "slope": r.slope,
                            "structure": r.structure} for r in grid},
        "ratio_src": grid_src,
        "flags": list(v.flags) + box_flags, "tone": {k: round(x, 2) for k, x in sorted(tone.items(), key=lambda kv: -kv[1])},
    }
    if not a.no_log:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
    if a.discord:
        try:
            ok = post_discord(discord_text(now, a.check, v, boxes, list(v.flags) + box_flags))
            print("discord: posted" if ok else "discord: FAILED (log line kept)", file=sys.stderr)
        except Exception as e:  # never lose the logged read over a webhook
            print(f"discord: FAILED ({type(e).__name__}: {e}); log line kept", file=sys.stderr)
    if a.json:
        print(json.dumps(rec, indent=1))
        return
    print(f"### 🔭 Market Vision — {now:%H:%M} ET ({rec['mode']}, {len(rows)} NYSE+Nasdaq common stocks)")
    print(v.render())
    for k, b in boxes.items():
        print(f"- {k} box **{b.box}**: {b.detail()}")
    for f in box_flags:
        print(f"⚠️ {f}")
    print("\n| ETF | chg % (" + ("vs prior close" if pre else "from open") + ") |\n|---|---:|")
    for k, x in rec["tone"].items():
        side = "off" if k in OFFENSE else ("def" if k in DEFENSE else "")
        print(f"| {k}{' ('+side+')' if side else ''} | {x:+.2f} |")


if __name__ == "__main__":
    main()
