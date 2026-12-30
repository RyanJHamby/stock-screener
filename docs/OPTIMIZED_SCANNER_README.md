# Scan speed

`run_optimized_scan.py` starts one stock at a time and waits between them, so that Yahoo doesn't
block it. The wait decides how long a scan takes. All workers share it, so more workers only help
when a download takes longer than the wait.

| Option | Wait | Shortest time for 3,700 stocks |
|---|---|---|
| `--conservative` (the daily GitHub scan) | 1 second | about 62 minutes |
| none | 0.5 seconds | about 31 minutes |
| `--aggressive` | 0.3 seconds | about 19 minutes |

Only the first row is measured, from the saved reports. The others are calculated and can take
longer. `--delay` sets another wait.

If Yahoo refuses a request, the scan adds up to 5 seconds to each wait and pauses for 30 seconds
after repeated refusals. If that happens often, use `--conservative`, and see
[Detecting rate limits](DETECTING_RATE_LIMITS.md).

- `--git-storage` saves fundamentals in `data/fundamentals_cache/` and reuses them. Use it for
  regular scans.
- `--resume` continues a scan that stopped, and `--clear-progress` starts over.
- `--test-mode` scans 100 stocks.

To run it every day, use [GitHub Actions](GITHUB_ACTIONS_SETUP.md) or [cron](SETUP_CRON_JOB.md).
