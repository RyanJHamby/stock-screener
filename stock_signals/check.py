"""Check one trade before making it: the evidence, and the effect on the holdings."""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from stock_signals.brief import (
    OUTPUT_VERSION,
    STALE_AFTER_DAYS,
    ScanError,
    clean_tickers,
    describe,
)
from stock_signals.holdings import CASH

RECENT_DAYS = 30
NOTHING = "Doing nothing is a normal answer. So is an index fund such as SPY."


def _effect(
    action: str, ticker: str, amount: float, holdings: List[Dict]
) -> Optional[Dict]:
    """The account before and after, or None if some values are unknown."""
    if not holdings or any(holding["value"] is None for holding in holdings):
        return None
    values = {holding["ticker"]: holding["value"] for holding in holdings}
    cash = values.pop(CASH, 0.0)
    held = values.get(ticker, 0.0)
    total = cash + sum(values.values())
    if action == "sell":
        after, total_after = held - amount, total
        new_money = 0.0
    else:
        # What the cash doesn't cover is money added to the account.
        new_money = max(0.0, amount - cash)
        after, total_after = held + amount, total + new_money
    if total_after <= 0:
        return None
    values[ticker] = after
    largest = max(values, key=lambda name: values[name])

    def percent(part: float, whole: float) -> float:
        return round(part / whole * 100, 1) if whole > 0 else 0.0

    return {
        "account_value": round(total, 2),
        "new_money_needed": round(new_money, 2),
        "weight_before_pct": percent(held, total),
        "weight_after_pct": percent(after, total_after),
        # Plain arithmetic, not a forecast.
        "account_loss_if_it_halves_pct": percent(after / 2, total_after),
        "largest_holding_after": {
            "ticker": largest,
            "weight_pct": percent(values[largest], total_after),
        },
    }


def check_trade(
    scan: Dict,
    action: str,
    ticker: str,
    amount: float,
    holdings: List[Dict],
    max_weight: Optional[float] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Say whether tested evidence supports a trade, and what it would do.

    The verdict is "supported" only if the method beat SPY in its test, today's scan
    gives this signal and the user's own limit is kept. Otherwise it is
    "not_supported", or "unknown" when the scan can't tell.
    """
    if action not in ("buy", "sell"):
        raise ScanError("action must be buy or sell")
    if not amount > 0 or amount == float("inf"):
        raise ScanError("amount must be more than 0 dollars")
    if max_weight is not None and not 0 < max_weight <= 100:
        raise ScanError("max weight must be from 0 to 100 percent")
    cleaned = clean_tickers([ticker])
    if not cleaned:
        raise ScanError("give a ticker, such as AAPL")
    ticker = cleaned[0]
    now = now or datetime.now(timezone.utc)
    held = next((h for h in holdings if h["ticker"] == ticker), None)
    if action == "sell" and holdings:
        if held is None:
            raise ScanError(f"{ticker} is not in your holdings")
        if held["value"] is not None and amount > held["value"] + 0.01:
            raise ScanError(
                f"you hold ${held['value']:,.2f} of {ticker}, less than the amount"
            )

    position = describe(ticker, scan)
    tested = (scan.get("method") or {}).get("tested")
    age = (now - datetime.fromisoformat(scan["generated_at"])).total_seconds() / 86400
    effect = _effect(action, ticker, amount, holdings)
    against, unknown, notes = [], [], []

    if not tested:
        unknown.append("The method behind these signals has not been tested.")
    elif not tested["passed"]:
        against.append(
            "The method behind these signals has not beaten SPY in tests, so its "
            f"signal is not a reason to {action}."
        )
    if position["status"] == "not_covered":
        unknown.append(f"The scan has no view on {ticker}.")
    elif position["status"] != f"{action}_signal":
        status = position["status"].replace("_", " ")
        against.append(f"The scan has no {action} signal for {ticker}: {status}.")
    if age > STALE_AFTER_DAYS:
        unknown.append(f"The scan is {age:.0f} days old.")
    if max_weight is not None and action == "buy":
        if effect is None:
            unknown.append("Your limit can't be checked without the holdings' values.")
        elif effect["weight_after_pct"] > max_weight:
            against.append(
                f"{ticker} would be {effect['weight_after_pct']}% of the account, over "
                f"your limit of {max_weight:g}%."
            )

    if effect is None:
        notes.append(
            "Give every holding's value, or its shares and price, to see the effect "
            "on your account."
        )
    today: date = now.date()
    recent = [
        h["ticker"]
        for h in holdings
        if h["bought_on"] and 0 <= (today - h["bought_on"]).days < RECENT_DAYS
    ]
    if recent:
        notes.append(
            f"Bought in the last {RECENT_DAYS} days: {', '.join(recent)}. People who "
            "trade most have tended to earn less."
        )

    signal = next((b for b in scan["buys"] if b["ticker"] == ticker), None)
    stop = signal.get("stop_loss") if signal and action == "buy" else None
    if action == "buy":
        notes.append("Decide when you would sell before you buy.")
    verdict = "not_supported" if against else "unknown" if unknown else "supported"
    return {
        "output_version": OUTPUT_VERSION,
        "as_of": scan["generated_at"],
        "action": action,
        "ticker": ticker,
        "amount": amount,
        "verdict": verdict,
        "reasons": against + unknown,
        "alternative": NOTHING,
        "evidence": {
            "method": scan.get("method"),
            "status": position["status"],
            "why": position["why"],
        },
        "effect": effect,
        "scan_stop_loss": stop,
        "notes": notes,
    }
