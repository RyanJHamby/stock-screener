# Scan output format

Each scan writes these files to `data/daily_scans/`:

| File | Contents |
|---|---|
| `scan_<date>_<time>.json` | Everything the scan found |
| `latest_scan.json` | Copy of the newest JSON |
| `latest_buys.csv` | One row per buy signal, for spreadsheets |
| `optimized_scan_<date>_<time>.txt` and `latest_optimized_scan.txt` | The text report |

Use the JSON in scripts and agents. The text report is for reading, and its layout can change.

```bash
python -c "import json; print([b['ticker'] for b in json.load(open('data/daily_scans/latest_scan.json'))['buys'][:10]])"
```

## JSON, schema version 1

`schema_version` goes up when a field is renamed, removed or changes meaning. New fields can
appear without a new version. A missing number is `null`.

| Field | Meaning |
|---|---|
| `generated_at` | When the scan finished, ISO 8601 with a UTC offset |
| `prices_through` | The last finished trading day in the prices, as `YYYY-MM-DD`. A day still trading is left out |
| `method` | What made the picks: `id`, `version` and `tested`. Scores are only comparable within one version |
| `settings` | Every limit used. `name` is `minervini` for the defaults, otherwise `custom` |
| `data_sources` | Which source supplied `stocks`, `prices` and `fundamentals` |
| `stats` | `universe`, `analyzed`, `error_rate` (0 to 1) and `seconds` |
| `market` | `regime`, `spy`, `breadth`, `buys_enabled` and the `reasons` for it |
| `buys` | All buy signals, best score first |
| `sells` | All sell signals, highest score first |
| `rejected` | Phase 2 stocks that were not buys, with the `reason`. Empty when `buys_enabled` is false |

| `phases` | Every analyzed ticker by trend phase: 1 base, 2 uptrend, 3 topping, 4 downtrend |
| `experiments` | Baskets followed live against SPY. Never recommendations. Empty unless the scan ran with `--experiments` |
| `previous` | The scan before this one: `generated_at`, `method`, `settings`, `universe`, and its `buys` and `sells` tickers. `null` if there was none |

`method.tested` is `null` if the method was never tested. Otherwise it has `passed` (did it beat
SPY), `period`, `annual_return`, `spy_annual_return`, `results` (a link) and `note`.

Each entry in `experiments` has `id`, `status`, `name`, `tested`, `started`, `basket_from` (when the
newest basket was fixed), `weights`, `error` and `record`. The record has `from`, `through`,
`sessions`, `return`, `spy_return`, `worst_drop` and `spy_worst_drop`, as fractions. It is `null`
before the first day of returns, or if `error` says why it is missing.

Each entry in `buys` has:

| Field | Meaning |
|---|---|
| `price`, `stop_loss`, `target` | Dollars. `target` is a fixed percent above the price, not a forecast |
| `score`, `score_parts` | Score out of 125, and the points from each part |
| `criteria` | The 8 Trend Template checks: `rule`, `value` found, `limit` and `passed` |
| `rs_slope` | 20-day slope of the stock/SPY ratio, percent per day |
| `risk_reward` | (target - price) / (price - stop) |
| `reasons` | The same reasons as the text report |
| `fundamentals` | Growth `figures` in percent, their `source` and `fetched_at`, and which are `missing` |

## Settings

The limits are in [`scan_settings.toml`](../scan_settings.toml). To try your own without editing it:

```bash
python run_optimized_scan.py --settings my_settings.toml
```

A file only needs the limits you change. A misspelled or impossible setting stops the scan.
`--min-price` and `--min-volume` override the file.
