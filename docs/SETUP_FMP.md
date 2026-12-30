# Setting up FMP fundamentals

Optional. [Financial Modeling Prep](https://site.financialmodelingprep.com/developer/docs) (FMP)
supplies quarterly statements. This uses FMP's current API and is tested with made-up answers in
its documented format, not yet with a live key. If you try it, please
[say how it went](https://github.com/RyanJHamby/stock-screener/issues/51).

## Setup

1. Create a key on FMP's site.
2. Add it to `.env`: `FMP_API_KEY=your_fmp_api_key_here`
3. Choose how to use it:

| Use | How | Requests |
|---|---|---|
| Snapshots of buy signals only. Scores and picks still come from the scan's own source | `python run_optimized_scan.py --use-fmp` | Two per buy signal, best scores first |
| Every stock's fundamentals, including the score | `fundamentals = "fmp"` in [`scan_settings.toml`](DATA_SOURCES.md) | Two per Phase 1 or 2 stock, so it needs a paid plan |

`--use-fmp` can't be combined with `--use-equibles`.

## What the snapshot adds

Operating and net margin, inventory in money, and the quarter the figures are for. Amounts are in
the company's reporting currency. A figure FMP doesn't have shows as `N/A`.

## Limits

- The [free plan](https://site.financialmodelingprep.com/pricing-plans) has 250 requests a day and
  covers 87 symbols, so most buy signals need a paid plan.
- Yahoo's figures are used when FMP doesn't have a stock, when a request fails, and for the rest of
  the run once FMP refuses the key or its limit is reached.
- Answers are cached in `data/cache/fmp/`: 6 hours in earnings season, otherwise 7 days.
- `--use-fmp` stops at 250 requests per run, whatever your plan.
