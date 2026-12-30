"""One-off: dated 2026 trades for each published method, $10,000 each, against VOO."""
import json, re, sys, traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import score_track_record as tr
from scripts.backtest_profitability import fetch_prices, slow_fetch
from scripts.backtest_ranking import download, fetch_membership, month_ends, simulate
from scripts.backtest_swing import DEAD_AFTER, build_market, part_to_sell, place_weights, trade
from src.filings import pick_profitable, profitability
from src.index_members import company_ids, listed, page_tables

CASH, COST = 10_000.0, 0.001
out = {}
iso = lambda d: str(pd.Timestamp(d).date())


def emit(name, value):
    text = json.dumps(value, default=float)
    print(f"PART {name} {len(text)}")
    for i in range(0, len(text), 8000):
        print(f"DATA {name} {text[i:i + 8000]}")


def published():
    """5 equal places. Fill from the newest report's highest-ranked buys not already held, at the
    next open. Sell at the printed stop, or at the next open once a report lists it as a sell."""
    folder = tr.ROOT / "data/daily_scans"
    reports = tr.load_reports(folder)
    sells = {}
    for r in reports:
        text = (folder / r.name).read_text(encoding="utf-8")
        at = text.find("TOP SELL SIGNALS")
        sells[r.name] = set(re.findall(r"SELL #\d+: (\S+)", text[at:])) if at >= 0 else set()
        extra = text[at:].split("ADDITIONAL SELLS")
        if len(extra) > 1:
            lines = [x for x in extra[1].splitlines() if re.fullmatch(r"\s*[A-Z][A-Z.\-]*(, [A-Z][A-Z.\-]*)*,?\s*", x)]
            sells[r.name] |= set(re.findall(r"[A-Z][A-Z.\-]*", " ".join(lines)))
    tickers = {p["ticker"] for r in reports for p in r.picks} | {"SPY", "VOO"}
    prices = tr.fetch_prices(tickers, reports[0].generated.date() - timedelta(days=10), tr.last_complete_day())
    tr.add_missing_splits(prices)
    days = prices["SPY"].index
    chosen, _ = tr.reports_by_entry(reports, days)
    print("published prices", len(prices), "of", len(tickers))

    ready = {}

    def usable(day, report):
        """Ranked buys that could be bought at this open. The same for every replay, so kept."""
        if day in ready:
            return ready[day]
        found = []
        for p in report.picks:
            b = prices.get(p["ticker"])
            if not p["stop"] or b is None or day not in b.index:
                continue
            seen = tr.price_session(report.generated, days)
            later = b["Stock Splits"][(b.index > seen) & (b["Stock Splits"] > 0)]
            ratio = later.prod() if len(later) else 1.0
            near = b.loc[:seen].tail(2)
            if p["price"] and len(near) and not near["Low"].min() * .7 <= p["price"] / ratio <= near["High"].max() * 1.3:
                continue
            if b.at[day, "Open"] <= p["stop"] / ratio:
                continue  # already under its stop at the open
            found.append((p["ticker"], p, p["stop"] / ratio))
        ready[day] = found
        return found

    def play(seed=None, top=50, places=5):
        rng = np.random.default_rng(seed) if seed is not None else None
        cash, held, log, values = CASH, {}, [], []
        start = days.get_loc(min(chosen))
        previous = CASH
        for t in range(start, len(days)):
            day = days[t]
            report = chosen.get(day)
            def close_out(k, price, why):
                nonlocal cash
                p = held.pop(k)
                got = p["shares"] * price * (1 - COST) + p["div"]
                cash += got
                log.append({"day": iso(day), "side": "SELL", "ticker": k, "price": price, "amount": got,
                            "why": why, "gain": got / p["cost"] - 1, "pl": got - p["cost"], "bought": p["day"]})
            for k in list(held):
                b = prices[k]
                if day not in b.index:
                    continue
                s = b.at[day, "Stock Splits"]
                # Yahoo prices are already split-adjusted, so shares and stop were set on that basis.
                held[k]["div"] += held[k]["shares"] * b.at[day, "Dividends"]
                if report and k in sells[report.name]:
                    close_out(k, b.at[day, "Open"], "scan listed it as a sell")
            if report and len(held) < places:
                choices = [c for c in usable(day, report) if c[0] not in held and c[1]['rank'] <= top]
                if rng is not None:
                    choices = [choices[i] for i in rng.permutation(len(choices))]
                for k, p, stop in choices[: places - len(held)]:
                    price = prices[k].at[day, "Open"]
                    spend = min(cash, previous / places)
                    if spend < 1:
                        break
                    cash -= spend
                    held[k] = {"shares": spend * (1 - COST) / price, "cost": spend, "stop": stop, "div": 0.0, "day": iso(day)}
                    log.append({"day": iso(day), "side": "BUY", "ticker": k, "price": price, "amount": spend,
                                "why": f"ranked #{p['rank']}, score {p['score']:.0f}, stop ${stop:.2f}"})
            for k in list(held):
                b = prices[k]
                if day in b.index and b.at[day, "Low"] <= held[k]["stop"]:
                    opened = b.at[day, "Open"]
                    if held[k]["day"] != iso(day) and opened < held[k]["stop"]:
                        close_out(k, opened, "opened below its stop")
                    else:
                        close_out(k, min(opened, held[k]["stop"]), "hit its stop")
            last = lambda k: prices[k]["Close"].loc[:day].iloc[-1]
            previous = cash + sum(p["shares"] * last(k) + p["div"] for k, p in held.items())
            values.append((iso(day), previous))
        still = [{"ticker": k, "bought": p["day"], "cost": p["cost"], "value": p["shares"] * last(k) + p["div"],
                  "gain": (p["shares"] * last(k) + p["div"]) / p["cost"] - 1} for k, p in held.items()]
        return log, still, values, cash

    log, still, values, cash = play()
    start = min(chosen)
    voo = prices["VOO"]
    voo_values = {iso(d): CASH * (1 + tr.total_return(voo, start, d, voo.at[d, "Close"])) for d in days[days >= start]}
    luck = [play(seed)[2][-1][1] for seed in range(200)]
    shots = {n: play(places=n)[2][-1][1] for n in (1, 3, 10, 20)}
    emit("published", {"log": log, "open": still, "cash": cash, "values": values, "voo": voo_values,
                       "random_from_top50": luck, "other_sizes": shots,
                       "voo_buy": float(voo.at[start, "Open"]), "report_sells": {k: len(v) for k, v in sells.items()}})


def swing():
    calendar = download(["SPY", "AAPL"], start="2003-06-01")["Close"]["SPY"].dropna().index
    ends = [d for d in month_ends(calendar) if d >= pd.Timestamp("2025-11-01")]
    members = fetch_membership(month_ends(calendar))
    members = {d: m for d, m in members.items() if d in ends}
    names = set().union(*members.values()) | {"SPY", "VOO"}
    data = download(names, start="2024-06-01")
    raw = download(names, start="2025-12-15", auto_adjust=False)["Close"]
    m = build_market(data, members)
    days, first = m.days, m.days.searchsorted(pd.Timestamp("2026-01-01"))
    weights = place_weights(5, "equal")
    official, official_trades, _ = trade(m, "breakout", "trail20", "spy", COST, "2026-01-01", "2100-01-01", weights)
    # The same loop as trade(), writing down each order.
    money, held, sells, buys, log, values = 1.0, {}, {}, [], [], [1.0]
    show = lambda i, t: raw[m.names[i]].get(days[t], np.nan) / m.close[t, i]
    for t in range(first, len(days)):
        money *= m.spy_open[t] / m.spy_close[t - 1]
        for i in sells:
            price = m.open[t, i] if np.isfinite(m.open[t, i]) else m.close[t - 1, i]
            p = held.pop(i)
            got = p["shares"] * price * (1 - COST)
            money += got
            log.append({"day": iso(days[t]), "side": "SELL", "ticker": m.names[i], "price": price * show(i, t), "amount": got,
                        "why": "closed 20% below its high", "gain": got / p["cost"] - 1, "pl": got - p["cost"], "bought": iso(days[p["day"]])})
        total = money + sum(p["shares"] * m.close[t - 1, i] for i, p in held.items())
        for i in buys:
            price = m.open[t, i]
            spend = min(money, total / 5) if len(held) < 5 else 0
            if spend > 1e-9 and np.isfinite(price):
                money -= spend
                held[i] = {"shares": spend * (1 - COST) / price, "price": price, "high": price, "day": t, "cost": spend}
                log.append({"day": iso(days[t]), "side": "BUY", "ticker": m.names[i], "price": price * show(i, t), "amount": spend,
                            "why": "1-year high on heavy volume, top 5% for momentum"})
        money *= m.spy_close[t] / m.spy_open[t]
        values.append(money + sum(p["shares"] * m.close[t, i] for i, p in held.items()))
        sells = {}
        for i, p in held.items():
            p["high"] = max(p["high"], m.close[t, i])
            part = part_to_sell("trail20", m.close[t, i], p["high"], p["price"], m.average50[t, i], t - p["day"] + 1)
            if not m.alive[t, i] and not m.alive[max(0, t - DEAD_AFTER + 1) : t, i].any():
                part = 1.0
            if part:
                sells[i] = part
        free = 5 - len(held) + len(sells)
        row = m.scores["breakout"][t]
        choices = np.flatnonzero(np.isfinite(row))
        buys = [i for i in choices[np.argsort(-row[choices], kind="stable")] if i not in held][:free] if free > 0 else []
    mine = pd.Series(values).pct_change().iloc[1:].to_numpy()
    print("swing matches the published backtest code:", np.allclose(mine, official.to_numpy()), len(official_trades))
    base = values[1]  # value at the first session's close, when the $10,000 goes in
    scale = CASH / base
    for e in log:
        for k in ("amount", "pl"):
            if k in e:
                e[k] *= scale
    t = len(days) - 1
    still = [{"ticker": m.names[i], "bought": iso(days[p["day"]]), "cost": p["cost"] * scale,
              "value": p["shares"] * m.close[t, i] * scale, "gain": p["shares"] * m.close[t, i] / p["cost"] - 1} for i, p in held.items()]
    voo = data["Close"]["VOO"].dropna()
    voo = voo[voo.index >= days[first]]
    lucky = []
    for seed in range(100):
        r, _, _ = trade(m, "breakout", "trail20", "spy", COST, "2026-01-01", "2100-01-01", weights, seed=seed, best_of=10)
        lucky.append(CASH * float((1 + r.iloc[1:]).prod()))
    emit("swing", {"log": log, "open": still, "in_spy": money * scale, "values": [(iso(d), v * scale) for d, v in zip(days[first:], values[1:])],
                   "voo": {iso(d): CASH * v / voo.iloc[0] for d, v in voo.items()}, "voo_buy": float(raw["VOO"][days[first]]),
                   "matches": bool(np.allclose(mine, official.to_numpy())), "random_from_top10": lucky})


def basket():
    calendar = fetch_prices(["SPY", "VOO"])[0]["SPY"].dropna().index
    last = pd.Series(calendar, index=calendar).groupby([calendar.year, calendar.month]).last()
    ends = [last[(2025, 6)], last[(2026, 6)]]
    members, ids = {}, {}
    for end in ends:
        tables = page_tables(end)
        members[end] = listed(tables)
        ids |= company_ids(tables)
    everyone = set().union(*members.values())
    with ThreadPoolExecutor(4) as pool:
        known = {(cik, end): profitability(f, end) if f else None
                 for cik, f in pool.map(slow_fetch, sorted({ids[t] for t in everyone if t in ids})) for end in ends}
    closes, adjusted, splits = (f.reindex(calendar) for f in fetch_prices(everyone | {"SPY", "VOO"}))
    picks, profits = {}, {}
    for end in ends:
        rows = {t: known.get((ids.get(t), end)) for t in members[end] if t in closes}
        table = pd.DataFrame.from_dict({t: r | {"cik": ids[t]} for t, r in rows.items() if r}, orient="index")
        day = calendar[calendar.get_loc(end) + 1]
        picks[day] = pick_profitable(table, closes.loc[end], splits)
        profits[iso(day)] = {t: float(table.at[t, "profitability"]) for t in picks[day].index}
        print("basket", iso(day), len(members[end]), "members", len(rows), "priced", len(table), "with filings", len(picks[day]), "held")
    old, new = sorted(picks)
    start = calendar[calendar >= "2026-01-01"][0]
    filled = adjusted.ffill()
    drift = lambda w, a, b: (lambda g: g / g.sum())(w * filled.loc[b, w.index] / filled.loc[a, w.index])
    first = drift(picks[old], old, start)
    returns, _ = simulate(adjusted.loc[start:], {start: first, new: picks[new]}, COST)
    values = CASH * (1 + returns).cumprod()
    at_new = drift(first, start, new)
    voo = adjusted["VOO"].loc[start:]
    worth = float(values.loc[new])
    end_w = drift(picks[new], new, calendar[-1])
    rows = lambda w: {t: float(v) for t, v in w.sort_values(ascending=False).items()}
    price = lambda d, w: {t: float(closes.ffill().at[d, t]) for t in w.index}
    emit("basket", {"start": iso(start), "switch": iso(new), "first": rows(first), "before_switch": rows(at_new), "second": rows(picks[new]),
                    "end": rows(end_w), "worth_at_switch": worth, "prices_first": price(start, first), "prices_switch": price(new, pd.Series(1, sorted(set(at_new.index) | set(picks[new].index)))),
                    "prices_end": price(calendar[-1], picks[new]), "profits": profits,
                    "growth_first": {t: float(filled.at[new, t] / filled.at[start, t] - 1) for t in first.index},
                    "growth_second": {t: float(filled.at[calendar[-1], t] / filled.at[new, t] - 1) for t in picks[new].index},
                    "values": [(iso(start), CASH)] + [(iso(d), float(v)) for d, v in values.items()],
                    "voo": {iso(d): CASH * v / voo.iloc[0] for d, v in voo.items()}})


{"published": published, "swing": swing, "basket": basket}[sys.argv[1]]()
