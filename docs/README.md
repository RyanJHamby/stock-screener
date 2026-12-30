# Documentation

Extended reference for the stock screener. Start with the top-level [README](../README.md).

## How it works

- [Methodology](METHODOLOGY.md): Trend Template criteria, phases, design choices
- [Technical details](TECHNICAL_DETAILS.md): scoring and stop-loss, matched to the code
- [Data sources](DATA_SOURCES.md): use your own files or Alpaca, or add a source
- [Output format and settings](OUTPUT_FORMAT.md): JSON and CSV fields, and changing the limits
- [Backtest results](RANKING_BACKTEST.md): what was tested against SPY, and what failed
- [Position management](POSITION_MANAGEMENT.md): read-only Robinhood analysis and stop recommendations
- [Roadmap](ROADMAP.md): ideas, none built

## Setup guides

- [Nightly scan from a fork](GITHUB_ACTIONS_SETUP.md): run daily scans on GitHub Actions
- [Cron job setup](SETUP_CRON_JOB.md): run locally on a schedule instead
- [Robinhood setup](ROBINHOOD_SETUP.md): read-only position management
- [FMP integration](SETUP_FMP.md): optional Financial Modeling Prep fundamentals
- [Equibles integration](SETUP_EQUIBLES.md): optional 10-Q and 10-K figures in buy signal snapshots
- [Notifications setup](NOTIFICATIONS_SETUP.md): email and Slack alerts

## Other

- [Scan speed](OPTIMIZED_SCANNER_README.md): what sets how long a scan takes
- [Detecting rate limits](DETECTING_RATE_LIMITS.md): diagnosing throttling
- [Position automation](POSITION_AUTOMATION.md): automated stop-loss reporting
- [Trade tracking](TRADE_TRACKING_SPREADSHEET.md): manual trade log template
