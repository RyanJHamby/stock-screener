# Data sources

The scan needs a stock list, daily prices and quarterly fundamentals. Choose a source for each in
the `[data]` table of [`scan_settings.toml`](../scan_settings.toml), or in your own `--settings` file.

| Job | Choices |
|---|---|
| `stocks` | `nasdaq` (default, all NASDAQ and NYSE stocks), `csv` |
| `prices` | `yfinance` (default), `alpaca`, `csv` |
| `fundamentals` | `yfinance` (default), `fmp` ([setup](SETUP_FMP.md)), `csv`, `none` |

Each report's JSON names the sources it used. You are responsible for following your provider's
terms. yfinance describes the Yahoo API as [for personal use only](https://pypi.org/project/yfinance/).

## Your own files

```toml
[data]
stocks = "csv"
prices = "csv"
fundamentals = "csv"
folder = "my_data"
```

```
my_data/
  stocks.csv               one ticker per row under a header; without it, every price file is scanned
  prices/SPY.csv           required, because stocks are compared with SPY
  prices/AAPL.csv
  fundamentals/AAPL.csv    optional
```

Prices need these columns, oldest or newest first. A stock needs at least 200 days; five years lets
the scan check for past collapses. Adjust prices for splits, or a split looks like a crash.

```csv
Date,Open,High,Low,Close,Volume
2026-12-28,270.1,273.4,269.8,272.9,41250000
```

Fundamentals have one row per quarter end. Every column after the first is optional. Leave a cell
empty if you don't have the figure: gaps are reported and never add points. Year-over-year growth
needs five quarters.

```csv
Quarter,revenue,eps,inventory,gross_profit
2026-09-30,114477000000,2.05,5900000000,54100000000
```

A stock without a fundamentals file gets the same neutral score as with `none`.

## Alpaca prices

Alpaca's free plan covers US stocks since 2016 at
[200 calls a minute](https://docs.alpaca.markets/us/docs/about-market-data-api). The scan makes one
call per stock, so keep `--delay` at 0.3 or more. Create a key, then set:

```bash
export ALPACA_API_KEY=your-key
export ALPACA_API_SECRET=your-secret
```

```toml
[data]
prices = "alpaca"
```

This source is tested with made-up responses, not yet with a live key.

## Adding a source

Add a class to `src/data/sources.py` with the one method its job needs, and list it in `SOURCES`.

| Job | Method | Returns |
|---|---|---|
| `stocks` | `symbols()` | List of tickers |
| `prices` | `daily_bars(ticker, years)` | DataFrame with Open, High, Low, Close and Volume by date. Pass it through `check_bars` |
| `fundamentals` | `quarterly(ticker)` | The dict from `summarize_quarters` |

- Return an empty result for an unknown ticker. Raise for a failed request, so it is counted as an error.
- Read keys from environment variables, and raise `SourceError` in `__init__` if one is missing.
- Pull requests are welcome if the source is off by default, has tests that need no key, and uses
  plain links without affiliate or tracking tags.
