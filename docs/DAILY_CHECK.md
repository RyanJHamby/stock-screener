# Daily check

`stock-signals` reads the newest published scan and answers: what are the signals and why, what
changed since the last scan, and which of my holdings need a look. It never places orders.

## Command

With [uv](https://docs.astral.sh/uv/), nothing needs installing:

```bash
uvx --from git+https://github.com/RyanJHamby/stock-screener stock-signals today --holdings AAPL,NKE
```

In a clone, use `python -m stock_signals` in place of `stock-signals`:

| Command | Result |
|---|---|
| `today` | The check, for reading |
| `today --holdings my.csv` | Tickers from the `ticker` or `symbol` column |
| `today --json` | The same, for scripts |
| `check buy NKE --amount 500 --holdings my.csv` | Whether evidence supports a trade, and its effect on your account |
| `stock NKE` | Everything the scan has on one stock, as JSON |
| `experiment` | Baskets followed live against SPY. Records, not recommendations |
| `mcp` | Runs the MCP server |

`--scan` takes the path or URL of another scan, such as your fork's or your own
`data/daily_scans/latest_scan.json`. The `STOCK_SIGNALS_SCAN` variable does the same.

## Agents

For Claude Code:

```bash
claude mcp add stock-signals -- uvx --from "stock-signals[mcp] @ git+https://github.com/RyanJHamby/stock-screener" stock-signals mcp
```

Other MCP clients can run the same command after `--`. There are four read-only tools:
`daily_brief`, `check_trade`, `explain_stock` and `live_experiments`.

## Check a trade first

Install the command once, then run it from any folder:

```bash
uv tool install --force git+https://github.com/RyanJHamby/stock-screener
uv tool update-shell   # only if your terminal can't find stock-signals
```

```bash
stock-signals check buy NKE --amount 500 --holdings my.csv --max-weight 20
```

| Verdict | Meaning |
|---|---|
| `supported` | The method beat SPY in its test, today's scan gives this signal, and your own limit is kept |
| `not_supported` | At least one of those is false. The reasons say which |
| `unknown` | The scan is old, doesn't cover the stock, or the method is untested |

The current method has not beaten SPY in tests, so today no trade comes back as `supported`. That is
the honest answer, not a fault. Doing nothing is a normal result.

The check also shows the stock's share of your account before and after, and how much the account
would lose if the stock halved. `--max-weight` is your own limit, and there is no default.

`my.csv` needs a `ticker` or `symbol` column, and either `value` or both `shares` and `price`. Many
broker exports already have these. `price` is today's price, not what you paid. `bought_on` is optional. Cash rows are recognized, and money
beyond your cash counts as added to the account. Results don't cover taxes.

## JSON

`output_version` goes up when a field is renamed, removed or changes meaning.

| Field | Meaning |
|---|---|
| `as_of`, `stale` | When the scan finished, and whether that is over 4 days ago |
| `prices_through` | The last trading day the scan used, or `null` for older scans |
| `method` | What made the picks and whether it beat SPY in tests ([format](OUTPUT_FORMAT.md)) |
| `warnings` | Limits to pass on to whoever acts on this |
| `holdings` | `status`, `why`, `needs_attention`, and `new_signal` if it started with this scan |
| `changes` | New buys, new sells and ended buys, or `null` without a previous scan |
| `top_buys` | The best scores, with price, stop and reasons |

`check` returns `verdict`, `reasons`, `evidence`, `effect` (`null` without every holding's value),
`scan_stop_loss` and `notes`.

A holding's `status` is `buy_signal`, `sell_signal`, `uptrend`, `base`, `topping`, `downtrend` or
`not_covered`. The last means the scan has no view, not that the stock is fine.

Your holdings are never sent anywhere: the whole scan is downloaded and checked on your computer.
An agent you connect does see them.
