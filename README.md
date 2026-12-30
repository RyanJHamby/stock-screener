# Stock Screener

A daily US stock screener that automates Mark Minervini's published Trend Template. It finds Phase 2 uptrends, checks relative strength against SPY and a fundamentals screen, then proposes a stop loss and risk/reward for each buy signal. The method is Minervini's, not mine; see [Credit](#credit).

**These signals have not beaten the market in tests.** An approximation of the price rules returned 9.3% a year against 14.2% for SPY from 2016 to 2026 ([results](docs/RANKING_BACKTEST.md)). Use them for research, not as a reason to buy.

[![Tests](https://github.com/RyanJHamby/stock-screener/actions/workflows/tests.yml/badge.svg)](https://github.com/RyanJHamby/stock-screener/actions/workflows/tests.yml)
[![Daily Scan](https://github.com/RyanJHamby/stock-screener/actions/workflows/daily_screening_git_storage.yml/badge.svg)](https://github.com/RyanJHamby/stock-screener/actions/workflows/daily_screening_git_storage.yml)
[![Python](https://img.shields.io/badge/Python-3.12+-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![Example scan output showing benchmark summary, market breadth, and top buy signals](assets/example-output.png)

Not financial advice. See the [disclaimer](#disclaimer).

## Try it

Requires Python 3.12+ and network access.

```bash
git clone https://github.com/RyanJHamby/stock-screener.git && cd stock-screener && python3 quickstart.py
```

This installs everything into `venv/`, scans 100 stocks and opens the results in your browser.
On Windows, use `python` instead of `python3`.

To get a scan every weekday without running anything yourself, [set up a fork](docs/GITHUB_ACTIONS_SETUP.md).

## Ask it every day, or let your agent

Reads the newest published scan. Nothing to set up, no key, and your holdings stay on your computer.
Needs [uv](https://docs.astral.sh/uv/).

```bash
uvx --from git+https://github.com/RyanJHamby/stock-screener stock-signals today --holdings AAPL,NKE
```

It shows the top signals and why, what changed since the last scan, and which holdings need a look.
`check` tells you whether tested evidence supports a trade before you make it, and `experiment` follows
a basket live against SPY. Add `--json` for scripts, or connect an agent such as Claude: [daily check guide](docs/DAILY_CHECK.md).

## What it does

- Fetches the NASDAQ/NYSE universe and five years of daily prices (yfinance). Scores use the last year.
- Classifies each stock into one of four trend phases and scores relative strength against SPY.
- Scores fundamentals (revenue, EPS, inventory) for Phase 1 and 2 stocks.
- Emits ranked buy and sell signals, with a stop loss and risk/reward for each buy.
- Emits buy signals only when SPY is in Phase 1 or 2 and at least 15% of stocks are in Phase 2.
- Runs on GitHub Actions each weekday after the close, uses finished trading days only, and commits the report to `data/daily_scans/`.
- Optionally reads Robinhood positions (read-only) and recommends trailing stops.

## Manual setup

```bash
git clone https://github.com/RyanJHamby/stock-screener.git
cd stock-screener
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # optional; every setting in it is off by default
python scripts/check_setup.py                 # shows what is configured
python run_optimized_scan.py --test-mode      # small scan of 100 stocks
python run_optimized_scan.py --conservative   # full market scan, about an hour
python dashboard.py                           # local dashboard on port 5050
```

If you use [just](https://github.com/casey/just), the [justfile](justfile) has short names for these. Reports are written to
`data/daily_scans/`; the newest is `latest_optimized_scan.txt`.

Run the tests with `pytest tests/ --ignore=tests/test_email_full.py`.

## How it works

```mermaid
graph LR
    U[Universe<br/>NASDAQ and NYSE] --> P[Prices<br/>finished days]
    P --> F[Fundamentals<br/>saved between scans]
    F --> C[Phase classifier]
    F --> R[Relative strength vs SPY]
    F --> Q[Fundamental score]
    C --> S[Signal engine]
    R --> S
    Q --> S
    S --> B[Buy signals<br/>stop loss and R/R]
    S --> L[Sell signals]
    B --> O[Daily report]
    L --> O
```

A buy signal requires a Phase 2 stock that passes 7 of Minervini's 8 Trend Template criteria:

1. Price above the 150 and 200 SMA
2. 150 SMA above the 200 SMA
3. 200 SMA rising for at least a month
4. 50 SMA above 150 SMA above 200 SMA
5. Price above the 50 SMA
6. Price at least 30% above the 52-week low
7. Price within 25% of the 52-week high
8. Relative strength slope of +0.15 or more

Details: [methodology](docs/METHODOLOGY.md), [scoring and stop loss](docs/TECHNICAL_DETAILS.md), [position management](docs/POSITION_MANAGEMENT.md), [roadmap ideas](docs/ROADMAP.md).

## Results

Taken from the 49 scan reports in `data/daily_scans/` (2026-09-01 to 2026-11-06), which ran on GitHub Actions:

| Measure | Range across reports |
|---|---|
| Universe size | 3,753 to 3,773 stocks |
| Stocks analyzed per run | 1,624 to 1,846 |
| Processing time | 62.6 to 62.9 minutes |
| Error rate | 3.4% to 8.8% |

Only about half the universe is analyzed on a given run. These figures are read from the saved reports, not from a benchmark run on named hardware.

Until December 30, 2026, most reports ran while the market was open and used that day's unfinished prices.

What has been tested against SPY, including what failed, is in the [backtest results](docs/RANKING_BACKTEST.md).

## Configuration

The scan's limits, such as the lowest buy score, stop range and target, are in
[scan_settings.toml](scan_settings.toml). Every report says which settings it used.

To use your own files, Alpaca prices or price data alone instead of Yahoo, see
[data sources](docs/DATA_SOURCES.md).

Scripts and agents should read `data/daily_scans/latest_scan.json` ([format](docs/OUTPUT_FORMAT.md)).

Integrations are optional and set in `.env` (see [.env.example](.env.example)):

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | Database for stored results |
| `EMAIL_FROM`, `EMAIL_PASSWORD`, `EMAIL_TO`, `EMAIL_SMTP_*` | Email notifications |
| `SLACK_WEBHOOK_URL` or `SLACK_BOT_TOKEN` | Slack notifications |
| `FMP_API_KEY` | Financial Modeling Prep fundamentals ([setup](docs/SETUP_FMP.md)) |
| `EQUIBLES_API_KEY` | 10-Q and 10-K figures in buy signal snapshots, with `--use-equibles` ([setup](docs/SETUP_EQUIBLES.md)) |
| `ROBINHOOD_USERNAME` | Read-only position tracking; the password is prompted, never stored |

## Credit

The ideas here are not mine.

- **Mark Minervini**: the Trend Template, the Stage 2 buy criteria, pivot-point entries and the risk approach, from *Trade Like a Stock Market Wizard* (2013) and *Think & Trade Like a Champion* (2017).
- **Stan Weinstein**: the four-stage market cycle behind the phase classification (*Secrets for Profiting in Bull and Bear Markets*).
- **William O'Neil and IBD**: the growth-fundamentals screen (CANSLIM) and relative strength ranking.

What is mine is the code that tries to automate those published criteria. I am not affiliated with or endorsed by any of these authors, and my version is an interpretation that differs in places. For example, the relative strength check uses a slope threshold where Minervini uses an RS rank. Read the books for the real method. More in [methodology](docs/METHODOLOGY.md).

## How this was built

I wrote this project with AI coding assistants. Claude Code agents opened some pull requests on `agent/*` branches, which I reviewed and merged. The signal logic follows Minervini's published method; the tests and the daily scan reports are the evidence of what it does.

## Disclaimer

For educational and informational purposes only. Not financial advice. Past performance does not guarantee future results, and trading involves risk of loss. The author is not responsible for losses from using this software.

## License

MIT. See [LICENSE](LICENSE). Contributions: see [CONTRIBUTING.md](CONTRIBUTING.md).
