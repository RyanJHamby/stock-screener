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
| `stock NKE` | Everything the scan has on one stock, as JSON |
| `mcp` | Runs the MCP server |

`--scan` takes the path or URL of another scan, such as your fork's or your own
`data/daily_scans/latest_scan.json`. The `STOCK_SIGNALS_SCAN` variable does the same.

## Agents

For Claude Code:

```bash
claude mcp add stock-signals -- uvx --from "stock-signals[mcp] @ git+https://github.com/RyanJHamby/stock-screener" stock-signals mcp
```

Other MCP clients can run the same command after `--`. There are two read-only tools:
`daily_brief(holdings, limit)` and `explain_stock(ticker)`.

## JSON

`output_version` goes up when a field is renamed, removed or changes meaning.

| Field | Meaning |
|---|---|
| `as_of`, `stale` | When the scan finished, and whether that is over 4 days ago |
| `method` | What made the picks and whether it beat SPY in tests ([format](OUTPUT_FORMAT.md)) |
| `warnings` | Limits to pass on to whoever acts on this |
| `holdings` | `status`, `why`, `needs_attention`, and `new_signal` if it started with this scan |
| `changes` | New buys, new sells and ended buys, or `null` without a previous scan |
| `top_buys` | The best scores, with price, stop and reasons |

A holding's `status` is `buy_signal`, `sell_signal`, `uptrend`, `base`, `topping`, `downtrend` or
`not_covered`. The last means the scan has no view, not that the stock is fine.

Your holdings are never sent anywhere: the whole scan is downloaded and checked on your computer.
An agent you connect does see them.
