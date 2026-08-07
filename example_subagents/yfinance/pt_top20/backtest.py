"""Leakage-safe daily backtest primitives.

Signals use adjusted closes through session t. Orders are executed at the next
available session's unadjusted open (never at the signal close). Dividends are
credited as cash on the ex-date; Yahoo's split-adjusted OHLC is used as supplied
and split events are retained in the audit.
"""
from __future__ import annotations
import csv, json, math, random, statistics
from collections import defaultdict
from pathlib import Path


def read_market_panel(path):
    out = defaultdict(dict)
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                close = float(r["close"]); adj = float(r.get("adjclose") or close)
                if close <= 0 or adj <= 0: continue
                out[r["date"]][r["symbol"]] = {
                    "open": float(r.get("open") or close), "close": close,
                    "adjclose": adj, "volume": float(r.get("volume") or 0)
                }
            except (KeyError, TypeError, ValueError):
                continue
    return dict(sorted(out.items()))


def read_panel(path):
    """Compatibility view returning adjusted-close prices."""
    return {d: {s: x["adjclose"] for s, x in row.items()} for d, row in read_market_panel(path).items()}


def load_events(raw):
    div, splits = defaultdict(lambda: defaultdict(float)), []
    for p in Path(raw).glob("*_events.csv"):
        with p.open(newline="") as f:
            for r in csv.DictReader(f):
                try:
                    import datetime
                    date = datetime.datetime.fromtimestamp(float(r["timestamp"]), datetime.timezone.utc).date().isoformat()
                    if r.get("event_type") == "dividends": div[date][r["symbol"]] += float(r.get("amount") or 0)
                    elif r.get("event_type") == "splits": splits.append(r)
                except (KeyError, TypeError, ValueError, OverflowError): pass
    return div, splits


def _stdev(x): return statistics.stdev(x) if len(x) > 1 else 0.0


def _targets(hist, active, mode, cap):
    if not active: return {}
    if mode == "vol":
        inv = {}
        for s in active:
            rs = [hist[s][j] / hist[s][j-1] - 1 for j in range(max(1, len(hist[s])-21), len(hist[s]))]
            inv[s] = 1 / max(_stdev(rs), 1e-9)
        total = sum(inv.values()); raw = {s: inv[s] / total for s in active}
    else: raw = {s: 1 / len(active) for s in active}
    # Water-filling preserves the cap; unlike normalizing after clipping, it
    # never silently turns a capped position back into an overweight position.
    result, remaining = {}, 1.0
    pending = set(active)
    while pending and remaining > 1e-12:
        share = remaining / len(pending)
        fixed = {s for s in pending if raw[s] >= cap or share >= cap}
        if not fixed: result.update({s: min(cap, share) for s in pending}); break
        for s in fixed: result[s] = cap
        remaining -= cap * len(fixed); pending -= fixed
    return {s: w for s, w in result.items() if w > 0}


def run(prices, windows=(25, 100, 250), commission=0.0005, slippage=0.0005,
        mode="equal", cap=.20, dividends=None):
    """Run on either ``date -> symbol -> adjusted price`` or market-panel rows."""
    dates = list(prices); syms = sorted({s for d in dates for s in prices[d]})
    panel = prices
    market = bool(panel and panel[dates[0]] and isinstance(next(iter(panel[dates[0]].values())), dict))
    if not market:
        panel = {d: {s: {"open": v, "close": v, "adjclose": v} for s, v in row.items()} for d, row in prices.items()}
    short, mid, long = windows
    hist, units, cash = defaultdict(list), defaultdict(float), 1.0
    ledger, curve, targets_by_signal = [], [], []
    dividends = dividends or defaultdict(dict)
    for i, d in enumerate(dates):
        row = panel[d]
        # Corporate distributions are cash, not an accidental price return.
        for s, amount in dividends.get(d, {}).items(): cash += units[s] * amount
        value = cash + sum(units[s] * row[s]["close"] for s in units if s in row)
        curve.append((d, value))
        for s in syms:
            if s in row: hist[s].append(row[s]["adjclose"])
        if i + 1 >= len(dates): continue
        target = {}
        for s in syms:
            h = hist[s]
            if len(h) >= long and h[-1] > sum(h[-short:])/short and sum(h[-short:])/short > sum(h[-long:])/long:
                target[s] = 1
        target = _targets(hist, list(target), mode, cap)
        targets_by_signal.append({"signal_date": d, "symbols": sorted(target)})
        nextd, nxt = dates[i+1], panel[dates[i+1]]
        for s in syms:
            if s not in nxt: continue  # unavailable names remain observable in audit
            old_weight = units[s] * row[s]["close"] / value if value and s in row else 0
            delta = target.get(s, 0) - old_weight
            if abs(delta) < 1e-12: continue
            px = nxt[s]["open"]
            notional = value * abs(delta); fee, slip = notional*commission, notional*slippage
            cash -= value * delta + (fee + slip if delta > 0 else fee + slip)
            units[s] += value * delta / px
            ledger.append({"signal_date": d, "execution_date": nextd, "symbol": s,
                           "side": "BUY" if delta > 0 else "SELL", "quantity": value*delta/px,
                           "price": px, "notional": notional, "weight_change": delta,
                           "commission": fee, "slippage": slip})
    vals = [v for _, v in curve]
    rets = [vals[i]/vals[i-1]-1 for i in range(1,len(vals)) if vals[i-1]]
    peak, dd = 0, []
    for v in vals: peak=max(peak,v); dd.append(v/peak-1 if peak else 0)
    years=max(len(vals)/252, 1/252)
    m = {"start_value": vals[0] if vals else 1, "end_value": vals[-1] if vals else 1,
         "total_return": vals[-1]/vals[0]-1 if vals and vals[0] else None,
         "annualized_return": (vals[-1]/vals[0])**(1/years)-1 if vals and vals[0] and vals[-1]>=0 else None,
         "annualized_volatility": _stdev(rets)*math.sqrt(252), "max_drawdown": min(dd) if dd else 0,
         "trades": len(ledger), "turnover": sum(abs(x["weight_change"]) for x in ledger),
         "cash_end": cash, "position_limit": cap}
    return {"metrics": m, "curve": curve, "ledger": ledger, "universe": syms,
            "windows": windows, "mode": mode, "targets_by_signal": targets_by_signal}


def bootstrap(curve, n=1000, seed=7):
    vals=[v for _,v in curve]; rets=[vals[i]/vals[i-1]-1 for i in range(1,len(vals)) if vals[i-1]]
    if not rets: return {"n":0,"ci95":None}
    rng=random.Random(seed); samples=[]
    for _ in range(n):
        x=1
        for r in rng.choices(rets,k=len(rets)): x*=1+r
        samples.append(x-1)
    samples.sort(); return {"n":n,"seed":seed,"ci95":[samples[int(.025*n)],samples[int(.975*n)-1]]}


def write_result(result, out):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    for name, rows in [("trade_ledger.csv",result["ledger"]), ("equity_curve.csv", [{"date":d,"value":v} for d,v in result["curve"]])]:
        with (out/name).open("w",newline="") as f:
            fields=list(rows[0]) if rows else (["signal_date","execution_date","symbol"] if "ledger" in name else ["date","value"])
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    result["bootstrap"]=bootstrap(result["curve"])
    (out/"metrics.json").write_text(json.dumps(result,indent=2))
    vals=[v for _,v in result["curve"]]; mn=min(vals) if vals else 0; mx=max(vals) if vals else 1; span=mx-mn or 1
    pts=' '.join(f'{40+i*920/max(len(vals)-1,1):.1f},{380-(v-mn)*340/span:.1f}' for i,(_,v) in enumerate(result["curve"]))
    (out/"equity_curve.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="420"><polyline fill="none" stroke="steelblue" points="{pts}"/><text x="40" y="20">Equity curve; next-open execution</text></svg>')
