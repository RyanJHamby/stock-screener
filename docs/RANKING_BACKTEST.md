# Does a different ranking beat SPY?

**Nothing here has passed, so nothing here is a recommendation.** From 2016 to 2026:

| Question | Tested | Per year | SPY | Result |
|---|---|---|---|---|
| 1 | Six price rankings, 50 stocks (selected one) | 13.1% | 14.2% | Failed |
| 1 | Trend Template price rules, up to 50 stocks | 9.3% | 14.2% | For reference |
| 3 | The most profitable 30% of the S&P 500 | 16.6% | 14.2% | Promising, not a clean pass |
| 4 | Swing trading 1 to 20 very strong stocks (default, 5) | 9.8% | 14.2% | Failed at every size |

Each question's rules were committed to this file before its first run, and the results were added
afterwards, pass or fail. Full figures are in [backtest/](backtest/). To rerun them:

```bash
python scripts/backtest_ranking.py
SEC_CONTACT=you@example.com python scripts/backtest_profitability.py
SEC_CONTACT=you@example.com python scripts/backtest_swing.py
```

## First question: price rankings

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

### Result: failed

Prices through 2026-12-30, whose session was still open when this ran. Yearly returns after 0.10% costs:

| | 2005 to 2015 | 2016 to 2026 | Sharpe, 2016 on | Worst drop, 2016 on |
|---|---|---|---|---|
| SPY | 7.0% | **14.2%** | 0.83 | -34% |
| `mom` (selected) | 8.9% | 13.1% | 0.65 | -36% |
| `mom_adj` | 7.6% | 11.7% | 0.64 | -37% |
| `mom_adj_buffer` | 7.6% | 11.6% | 0.64 | -38% |
| `mom_adj_trend` | 11.7% | 5.2% | 0.39 | -28% |
| `lowvol` | 9.3% | 9.5% | 0.69 | -36% |
| `mom_lowvol` | 7.4% | 9.4% | 0.65 | -35% |
| `equal` | 11.9% | 12.7% | 0.75 | -40% |
| `template` | 6.2% | 9.3% | 0.57 | -28% |

- `mom` passed one of the five checks: it beat `equal`. It beat SPY in 4 of 11 years. The 90%
  interval for its yearly excess return is -5.6 to +5.0 points.
- **These figures flatter every stock strategy.** Yahoo has prices for only 62% of members in 2005,
  80% in 2016 and 99% in 2026, most likely because the rest were later acquired or delisted.
  `equal` beating SPY by 5 points a year before 2016 is largely this effect.
- The rebuilt membership matches the page as it stood on the day for 499 of 503 stocks in 2025, 474
  of 505 in 2017 and 400 of 500 in 2007. The differences weren't traced; renamed tickers are one likely cause.
- `template` is not the daily scan. It has no fundamentals score and no stops, and rebalances monthly.
- French's portfolios agree. Large winners returned 13.8% a year from 2016 to October 2026, against
  14.6% for the market. Since 1927 they returned 13.5% against 10.3%.

## Second question: profitable companies

Written after the first results and before this run. The long-hold screener in
`stock-screener-long-hold` favors companies with high returns on capital. It has never been
backtested, and Yahoo has no point-in-time fundamentals to do it with. Kenneth French's portfolios of
large companies with high operating profitability test the central idea, with delisted stocks included.

It is worth building only if large, highly profitable companies beat the whole market in both
periods, 2005 to 2015 and 2016 to today. These portfolios have no trading costs, so this is a low bar.

### Result: worth building

| Yearly return | Large, profitable | Whole market |
|---|---|---|
| July 1963 to October 2026 | 12.0% | 10.8% |
| 2005 to 2015 | 9.0% | 7.4% |
| 2016 to October 2026 | 16.5% | 14.6% |

Real funds have not matched this. After fees, from January 2016 to December 2026, the quality ETFs
QUAL and SPHQ returned 13.4% and 14.2% a year, against 14.3% for SPY (a one-off check on Yahoo
prices, not part of the scripts).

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

### Result: promising, not a clean pass

| Yearly return after 0.10% costs | July 2011 on | 2016 on | Sharpe, 2016 on | Worst drop, 2016 on |
|---|---|---|---|---|
| Most profitable 30% | 15.8% | **16.6%** | 0.89 | -32% |
| SPY | 13.6% | 14.2% | 0.83 | -34% |
| Every member, equal weight | 13.0% | 13.1% | 0.78 | -39% |

- Four of the five checks pass. It beat SPY in 7 of 11 years, and the 90% interval for its yearly
  excess return is +0.2 to +4.8 points.
- **The survivorship check depends on what counts as missing.** The script as first run also counted
  companies whose filings it couldn't read, which gives 14.0% and fails. The written rule counts only
  missing prices, which gives 15.6% and passes. The stricter answer stands, because choosing the
  kinder one after seeing both would defeat the point.
- It held Apple, Microsoft and Nvidia at up to 48% of the money, so part of the gain is large
  technology companies doing well. The quality ETFs above, built on a similar idea, didn't beat SPY.

## Fourth question: a few very strong stocks

Written before the first run. It replaces a version fixed at 3 stocks, which was never run. The goal is
a swing trading slice, such as 20% of a Roth IRA. The user picks the amount, the number of stocks and
the weights. The method picks the stocks and says when to sell.

**Pool.** S&P 500 members at the previous month's end. All decisions use closes, and all trades happen
at the next session's open.

**Strong enough** means all of these, on the same day:

- SPY is above its 200-day average.
- The stock passes the first seven Trend Template price rules.
- Its `mom_adj` score is in the top 5% of the pool.
- One entry signal: `breakout`, a 1-year high close on at least 1.4 times the 50-day average volume,
  or `pullback`, a close back above the 10-day average after a close below it.

If more stocks qualify than there are free places, the highest scores win. If none qualify, there is
no pick, which is a normal result.

**Sell rules.** Nobody can call a peak in advance, so these give back part of a gain to find out it has
ended:

| Name | Sell when the close is |
|---|---|
| `trail10` | 10% below the highest close since buying |
| `trail20` | 20% below the highest close since buying |
| `trend` | below the 50-day average, or 10% below the purchase price |
| `time` | the 60th since buying, or 10% below the purchase price |
| `gradual` | 10% below the highest close for half of it, 20% below for the rest |

**Unused money** sits in SPY or in cash at 0%.

**Sizes and weights.** 1, 3, 5, 10 and 20 places, each `equal` or `ranked`. Ranked places are weighted
n, n-1, ... 1, and the strongest new pick takes the largest free place. The default is **5 places, equal
weights**, chosen now, so it can't be the best cell picked afterwards.

**Costs.** 0.10% of every stock trade for spread and slippage, also 0.25%. No tax, as in a Roth IRA.
Moving unused money in and out of SPY is free. A stock whose prices stop is sold at its last price.

**Selection.** 2 entries x 5 sell rules x 2 uses of unused money = 20 rules. The one with the best
information ratio against SPY in 2005 to 2015, averaged over 3, 5 and 10 places at equal weights, is
judged on 2016 on, at all 10 sizes and weights. The same rule is then judged once more with buys
limited to the most profitable 30% of companies from the third question. So the held-out period gets
two looks here, and the earlier questions already used it. A narrow pass would be weak evidence.

**A size and weight passes only if, from 2016 on:**

1. it returns more than SPY at 0.10% and at 0.25% costs,
2. its Sharpe ratio is at least SPY's,
3. it still beats SPY after the survivorship penalty, counting missing prices only,
4. it beats SPY in at least 75% of 100 runs that pick at random among the highest scores that qualify
   (twice the number of places, at least 10), so it doesn't rest on a few lucky picks,
5. it beats the median of 100 runs that buy random members on days when SPY is above its 200-day
   average, with the same sell rule. Those share the missing stocks. And
6. the next size down and up, at the same weights, also beat SPY at 0.10% costs.

The method is recommended only if the default passes. Also reported: the range across those runs, the
worst drop for the slice and for an account with 80% in SPY and the split reset each January, the
share of days with no position, how long positions lasted, and how much of each winner's best gain
was kept.

### Result: failed at every size and weighting

The rule selected on 2005 to 2015 was `breakout`, `trail20`, with unused money in SPY. From 2016 on,
after 0.10% costs, with SPY at 14.2% a year, a Sharpe ratio of 0.83 and a worst drop of -34%:

| Places | Equal | Ranked | Worst drop, equal | Random among the strongest, 5% to 95% | Random members, median |
|---|---|---|---|---|---|
| 1 | 0.5% | 0.5% | -49% | -2.8% to 7.8% | 9.8% |
| 3 | 10.3% | 6.9% | -25% | 5.5% to 12.7% | 10.6% |
| **5 (default)** | **9.8%** | 10.7% | -28% | 6.2% to 11.7% | 11.3% |
| 10 | 8.9% | 10.0% | -28% | 6.3% to 9.1% | 12.2% |
| 20 | 8.9% | 8.9% | -29% | 8.3% to 9.3% | 11.8% |

The last two columns are for equal weights.

- **The strong picks did worse than random ones.** At every size with equal weights, buying random
  members with the same sell rule had a higher median return than buying the strongest breakouts.
- **The sell rule didn't keep most of the gains.** At the default size, trades that got at least 10%
  ahead kept a median 21% of their best gain. 43% of trades made money, and the median trade lost 4%.
- Positions lasted a median of 169 trading sessions, from 25 to 645 for the middle 80%.
- An account with 80% in SPY and 20% in the default returned 13.4% a year, against 14.2% for SPY
  alone. Its worst drop was -32%, against -34%.
- Limiting buys to profitable companies gave 7.2% to 12.4% a year, so that failed at every size too.
- These figures are from a second run. The first counted no prices as missing, which set the
  survivorship penalty to zero. It had already failed at every size.

## Live record

The most profitable basket from the third question is now followed on new prices, because more tests
on the same years prove little. `scripts/track_basket.py` fixes a basket in
[live_basket/](live_basket/), and it counts from the close of the next trading day. A new one is due
each July. The "Live basket record" workflow scores it against SPY every Saturday.

It started mid-year, in December 2026, so the first basket is held for about six months, where the
backtest always held for a year. The record is an experiment, not a recommendation.
