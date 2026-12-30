# Setting Up Equibles Fundamentals

Optional. With `--use-equibles`, the buy signal snapshots use figures from each company's 10-Q and 10-K, read from the [Equibles API](https://equibles.com/docs/api). Without the flag, a scan runs exactly as before.

It changes the snapshot text only. Scores and picks still come from yfinance data.

## Setup

1. Create a free API key at [equibles.com/dashboard/apikeys](https://equibles.com/dashboard/apikeys).
2. Add it to `.env`:

   ```bash
   EQUIBLES_API_KEY=your_equibles_api_key_here
   ```

3. Run a scan:

   ```bash
   python run_optimized_scan.py --use-equibles
   ```

`--use-equibles` and `--use-fmp` can't be combined.

## What changes in the snapshot

- Revenue, diluted EPS, gross margin and inventory come from the filings when available.
- Operating margin and net margin are added, each with its change from the previous quarter.
- Each metric line is tagged `[Equibles]` or `[yfinance]` so mixed snapshots show which source each figure came from.
- A closing line names the Equibles fiscal quarter and filing date.

Example lines for AMD:

```
✓ Revenue: ACCELERATING strongly (YoY: +44.7%, QoQ: +16.0%) [Equibles]
  QoQ Trend (last 4Q): +11.1% → -0.2% → +12.5% → +16.0%
✓ EPS: STRONG growth (YoY: +94.7%, QoQ: +5.8%) [Equibles]
  QoQ Trend (last 4Q): N/A → N/A → +64.3% → +5.8%
• Margins: Stable/slightly up (53.9%, +0.1pp QoQ) [Equibles]
• Operating margin: 21.2% (+3.9pp QoQ) [Equibles]
• Net margin: 18.2% (-1.8pp QoQ) [Equibles]
⚠ Inventory: BUILDING (+35.4% QoQ, ratio: 0.86) [Equibles]
  → Potential demand weakness or production ramp
  Note: Detailed breakdown (raw/WIP/finished) not available via API
  Equibles filing: FY2026 Q3, filed 2026-11-04
```

## When yfinance is used instead

- **A line is missing.** Banks report no gross profit or inventory, for example. That line keeps its yfinance value.
- **An EPS quarter is missing.** A 10-K usually states EPS for the year only, so the fourth quarter is often not available. If the latest, previous or year-ago quarter is missing, the EPS line stays on yfinance. If another quarter is missing, the trend shows `N/A` there.
- **yfinance has a newer quarter.** The whole snapshot stays on yfinance until the 10-Q or 10-K is filed.
- **A request fails.** That stock stays on yfinance.
- **The daily limit is reached.** The remaining stocks stay on yfinance.

## Limits

- The free tier allows 100 requests a day and each stock takes six, so about 16 buy signals. The highest scores go first.
- Responses are not cached, so running the scan again uses new requests.
- Buy signals only. Sell signal snapshots stay on yfinance.
