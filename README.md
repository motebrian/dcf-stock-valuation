# DCF Stock Valuation

A free Streamlit app for estimating the intrinsic value per share of US-listed companies using a discounted cash flow (DCF) model. It pulls the latest reported figures for a ticker, lets you set the assumptions for three scenarios (Bear, Base and Bull), and shows the implied value per share against the latest close.

## Features

- Enter a US stock ticker (for example, GOOGL, AAPL, MSFT).
- Fetch the latest reports through Yahoo Finance. Base-year figures are the sum of the quarters reported since the last fiscal year-end (year to date), and balance-sheet items come from the latest quarter-end.
- Review and edit the base year: revenue, EBITDA, D&A, pre-tax income, current tax, capex, working capital, and an estimate for the rest of the fiscal year.
- Review and edit the equity bridge: cash, debt, preferred stock, non-marketable securities, other adjustments, and shares outstanding.
- Set revenue growth, capex (% of revenue), and working-capital growth for each of five forecast years, per scenario, plus WACC and terminal growth for each scenario.
- Choose the mid-year or end-of-year discounting convention.
- Calculate enterprise value, equity value, value per share, and implied upside or downside versus the latest close.
- View the base-case forecast, a WACC / terminal-growth sensitivity table, and a comparison chart across scenarios.
- Download the forecasts as CSV.

## How the valuation works

1. **Base year.** Flows are the year-to-date totals from the latest reports. Margin, D&A and tax rate are calculated from these base-period figures. Forecast revenue starts from base-period revenue plus your estimate for the rest of the fiscal year.
2. **Forecast.** Revenue grows at each scenario's rate. EBITDA and D&A are fixed percentages of revenue. Taxes apply to EBIT. Capex is a percentage of revenue. The working-capital balance grows at its own rate, and the cash effect is the decrease in that balance.
3. **Unlevered free cash flow.** Each year's unlevered FCF is EBIT after tax, plus D&A, less capex, plus the working-capital cash effect.
4. **Terminal value.** The Gordon Growth formula is applied to Year 5 cash flow. The terminal growth rate must be lower than the WACC.
5. **Equity value.** Enterprise value plus cash, minus debt, minus preferred stock, plus non-marketable securities, plus any other adjustments. Value per share is equity value divided by shares outstanding.

All monetary inputs and outputs are in **USD millions**, and shares outstanding is in **millions**. Per-share values are in USD.

## Important: check the inputs

The default assumptions are generic placeholders, not forecasts for any particular company. Before relying on a result, set the base year, equity bridge and scenario assumptions from the latest 10-Q or 10-K for that company. The app asks you to confirm this before showing the valuation as final.

## Data and limitations

The app uses `yfinance` to access Yahoo Finance data. `yfinance` is an unofficial open-source interface, not an official Yahoo Finance API. Data availability, field coverage, and request limits can change, and Yahoo sometimes returns no data for a valid ticker. The app retries automatically, and if the fetch still fails it reports the yfinance error.

The latest available daily close is not necessarily a live intraday quote. Figures retrieved from Yahoo Finance may be missing, stale, or defined differently from company filings. Preferred stock and non-marketable securities are not in the public feed and must be entered by hand. Operating leases, minority interests, stock-based compensation and dilution are not adjusted.

This is a simplified educational valuation tool, not investment advice. It does not replace analysis of company filings, cash-flow quality, dilution, leases, pensions, minority interests, or changing capital structure.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```
