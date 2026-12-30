# Ranking backtest: protocol

Written before the first run. The results go below the protocol, pass or fail.

**Question.** Can a simple monthly ranking of S&P 500 stocks beat SPY after costs?

**Universe.** S&P 500 members on each date, rebuilt from Wikipedia, so a stock is only eligible
while it was in the index. Wikipedia has since dropped its table of index changes, so dates after that
use the page as it stood on the day, and older dates undo the changes in the last version that had it. Yahoo has no prices for many companies that were
later delisted. The share missing is reported for every year.

**Timing.** Rank on the last close of the month, trade at the next session's close, hold for a
month. Prices are adjusted for splits and dividends. A holding that stops trading stays at its last
price until the next rebalance.

**Costs.** 0.10% of the value of every trade. Also reported at 0.25%.

**Candidates** (50 stocks, equal weight, unless noted):

| Name | Ranking |
|---|---|
| `mom` | 12-month return, skipping the latest month |
| `mom_adj` | Average rank of 12-month and 6-month returns, each skipping the latest month and divided by 1-year volatility |
| `mom_adj_buffer` | `mom_adj`, but a holding is kept until it falls out of the top 100 |
| `mom_adj_trend` | `mom_adj_buffer`, moving to cash at 0% while SPY is under its 200-day average |
| `lowvol` | Lowest 1-year volatility |
| `mom_lowvol` | Average of the `mom_adj` and `lowvol` ranks |

For reference only, never selected: `equal` (every member with prices) and `template` (up to 50
stocks passing all 8 Trend Template price rules, by relative strength slope). `template` has no
fundamentals, because point-in-time figures aren't available, so it approximates the daily scan.

**Selection.** The candidate with the best information ratio against SPY in 2005 to 2015, at 0.10%
costs, is the only one judged on the held-out period, 2016 to today.

**It passes only if, on the held-out period, all of these hold:**

1. Higher annual return than SPY at 0.10% costs, and at 0.25% costs.
2. Sharpe ratio (no cash rate) at least SPY's.
3. Higher annual return than `equal`. Both share the same missing stocks, so an edge that is only
   survivorship bias fails here.
4. Still ahead of SPY after a survivorship penalty: the share of members without prices, times 10
   points a year.

A 90% block-bootstrap interval for the yearly excess return is reported too. If it includes zero, the
edge is not statistically established, and the docs must say so.

**Independent check.** Kenneth French's US portfolios (CRSP data, which includes delisted stocks):
large-company winners against the whole market, over the same two periods and since 1927.

## Second question: profitable companies

Written after the first results and before this run. The long-hold screener in
`stock-screener-long-hold` favors companies with high returns on capital. It has never been
backtested, and Yahoo has no point-in-time fundamentals to do it with. Kenneth French's portfolios of
large companies with high operating profitability test the central idea, with delisted stocks included.

It is worth building only if large, highly profitable companies beat the whole market in both
periods, 2005 to 2015 and 2016 to today. These portfolios have no trading costs, so this is a low bar.

## Third question: can it be done with real stocks?

Written before the first run. One fixed method, with nothing to choose or tune:

- **Universe:** S&P 500 members at the last close of June, each year from 2011, when company filings
  became machine-readable.
- **Rank:** pretax income divided by shareholders' equity, from the latest annual report filed before
  that date. Companies with negative equity are left out.
- **Hold:** the top 30%, weighted by market value, from the next session until the following year.
  This copies the portfolios above, except that the universe is the S&P 500.
- **Costs and checks:** the same as for the first question, judged on 2016 to today.

The top holdings will often be the largest technology companies, so the test also reports the weight
of the five largest.
