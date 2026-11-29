# DCF Stock Valuation

A free Streamlit app for estimating the intrinsic value per share of US-listed companies using a discounted cash flow (DCF) model.

## Features

- Enter a US stock ticker (for example, GOOGL, AAPL, MSFT).
- Retrieve the latest available daily closing price through Yahoo Finance.
- Attempt to prefill shares outstanding and net debt from Yahoo Finance.
- Enter trailing 12-month free cash flow, year 1–10 growth, terminal growth, and discount rate.
- Calculate intrinsic value per share and implied upside/downside versus the latest available close.
- View the ten-year forecast and a discount-rate / terminal-growth sensitivity table.
- Download the projected cash flow forecast as CSV.

## Important valuation distinction

Choose the free cash flow definition that matches the discount rate:

- **FCFF (unlevered free cash flow):** discount using WACC. The DCF produces enterprise value; subtract net debt (total debt less cash) to estimate equity value, then divide by shares outstanding.
- **FCFE (free cash flow to equity):** discount using cost of equity. The DCF produces equity value directly; do not subtract net debt again.

All monetary inputs are in **USD millions**, and shares outstanding is in **millions**. The output is USD per share.

The Year 1–10 growth input is a single constant annual growth rate applied in each of the ten forecast years. Terminal value uses the Gordon Growth method. The discount rate must be greater than the terminal growth rate.

## Data and limitations

The app uses `yfinance` to access Yahoo Finance data. `yfinance` is an unofficial open-source interface, not an official Yahoo Finance API. Data availability, field coverage, and request limits can change. The latest available daily close is not necessarily a live intraday quote. Shares outstanding, cash, and debt retrieved from Yahoo Finance may be missing, stale, or defined differently from company filings. Review and correct those inputs before relying on a valuation.

This is a simplified educational valuation tool, not investment advice. It does not replace analysis of company filings, cash-flow quality, dilution, leases, pensions, minority interests, or changing capital structure.
