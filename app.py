import math
from datetime import date

import pandas as pd
import streamlit as st
import yfinance as yf


st.set_page_config(
    page_title="DCF Stock Valuation",
    page_icon="📈",
    layout="wide",
)

st.title("📈 DCF Stock Valuation")
st.caption("Estimate the intrinsic value of US-listed companies using a discounted cash flow model.")

st.info(
    "This is a valuation calculator, not investment advice. Market data is supplied by Yahoo Finance "
    "through yfinance, an unofficial interface. Verify important figures independently."
)


@st.cache_data(ttl=3600, show_spinner=False)
def get_company_data(symbol: str) -> dict:
    """Fetch the latest available daily close and selected company statistics."""
    ticker = yf.Ticker(symbol)
    history = ticker.history(period="5d", auto_adjust=False)

    if history.empty or history["Close"].dropna().empty:
        raise ValueError(
            f"No recent price history found for '{symbol}'. Check the ticker symbol "
            "and try again."
        )

    close_series = history["Close"].dropna()
    latest_close = float(close_series.iloc[-1])
    latest_date = close_series.index[-1].date()

    try:
        info = ticker.get_info()
    except Exception:
        info = {}

    shares = info.get("sharesOutstanding")
    total_debt = info.get("totalDebt")
    total_cash = info.get("totalCash")

    return {
        "name": info.get("longName") or info.get("shortName") or symbol.upper(),
        "currency": info.get("currency") or "USD",
        "price": latest_close,
        "price_date": str(latest_date),
        "shares_m": float(shares) / 1_000_000 if shares else None,
        "net_debt_m": (
            (float(total_debt or 0) - float(total_cash or 0)) / 1_000_000
            if total_debt is not None or total_cash is not None
            else None
        ),
    }


def run_dcf(
    starting_fcf_m: float,
    annual_growth: float,
    terminal_growth: float,
    discount_rate: float,
    years: int,
    shares_m: float,
    net_debt_m: float,
    cash_flow_type: str,
) -> tuple[dict, pd.DataFrame]:
    """Return DCF totals and year-by-year forecast. Monetary values are USD millions."""
    if discount_rate <= terminal_growth:
        raise ValueError("The discount rate must be greater than the terminal growth rate.")
    if shares_m <= 0:
        raise ValueError("Shares outstanding must be greater than zero.")

    rows = []
    pv_explicit = 0.0
    fcf = starting_fcf_m

    for year in range(1, years + 1):
        fcf *= 1 + annual_growth
        discount_factor = 1 / ((1 + discount_rate) ** year)
        present_value = fcf * discount_factor
        pv_explicit += present_value
        rows.append({
            "Year": year,
            "Projected FCF ($M)": fcf,
            "Discount factor": discount_factor,
            "Present value ($M)": present_value,
        })

    terminal_fcf = fcf * (1 + terminal_growth)
    terminal_value = terminal_fcf / (discount_rate - terminal_growth)
    pv_terminal_value = terminal_value / ((1 + discount_rate) ** years)
    enterprise_value = pv_explicit + pv_terminal_value

    if cash_flow_type == "FCFF (unlevered free cash flow)":
        equity_value = enterprise_value - net_debt_m
    else:
        # FCFE is already an equity cash flow; do not subtract net debt again.
        equity_value = enterprise_value

    intrinsic_per_share = equity_value / shares_m
    totals = {
        "pv_explicit_m": pv_explicit,
        "terminal_value_m": terminal_value,
        "pv_terminal_m": pv_terminal_value,
        "enterprise_value_m": enterprise_value,
        "equity_value_m": equity_value,
        "intrinsic_per_share": intrinsic_per_share,
    }
    return totals, pd.DataFrame(rows)


def sensitivity_value(
    starting_fcf_m, annual_growth, terminal_growth, discount_rate,
    years, shares_m, net_debt_m, cash_flow_type
):
    if discount_rate <= terminal_growth or shares_m <= 0:
        return float("nan")
    fcf = starting_fcf_m
    pv = 0.0
    for year in range(1, years + 1):
        fcf *= 1 + annual_growth
        pv += fcf / ((1 + discount_rate) ** year)
    tv = (fcf * (1 + terminal_growth)) / (discount_rate - terminal_growth)
    pv_tv = tv / ((1 + discount_rate) ** years)
    equity = pv + pv_tv
    if cash_flow_type == "FCFF (unlevered free cash flow)":
        equity -= net_debt_m
    return equity / shares_m


# --- Company lookup ---
st.subheader("1. Company")
ticker_col, load_col = st.columns([3, 1])
with ticker_col:
    symbol = st.text_input("US stock ticker", value="GOOGL", help="Examples: GOOGL, AAPL, MSFT, AMZN.")
with load_col:
    st.write("")
    st.write("")
    load_clicked = st.button("Load company data", type="primary", use_container_width=True)

if "company_data" not in st.session_state:
    st.session_state.company_data = None
if "loaded_symbol" not in st.session_state:
    st.session_state.loaded_symbol = None

if load_clicked:
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        st.error("Enter a ticker symbol first.")
    else:
        try:
            with st.spinner(f"Looking up {clean_symbol}..."):
                st.session_state.company_data = get_company_data(clean_symbol)
                st.session_state.loaded_symbol = clean_symbol
            st.success(f"Loaded {clean_symbol}.")
        except Exception as exc:
            st.session_state.company_data = None
            st.session_state.loaded_symbol = None
            st.error(str(exc))

company = st.session_state.company_data
if company and st.session_state.loaded_symbol != symbol.strip().upper():
    st.warning("The ticker has changed. Click **Load company data** to retrieve the new company's market data.")
    company = None

if company:
    st.markdown(f"**{company['name']}** · `{st.session_state.loaded_symbol}`")
    p1, p2, p3 = st.columns(3)
    p1.metric("Latest available closing price", f"${company['price']:,.2f}")
    p2.metric("Price date", company["price_date"])
    p3.metric("Data currency", company["currency"])
else:
    st.caption("Load a ticker to retrieve its latest available closing price and attempt to prefill shares and net debt.")

st.divider()

# --- DCF inputs ---
st.subheader("2. DCF assumptions")
st.caption("Enter monetary amounts in USD millions. The annual growth assumption is applied uniformly to each of the ten forecast years.")

cash_flow_type = st.selectbox(
    "Free cash flow definition",
    [
        "FCFF (unlevered free cash flow)",
        "FCFE (free cash flow to equity)",
    ],
    help=(
        "FCFF is discounted using WACC and produces enterprise value; subtract net debt to estimate equity value. "
        "FCFE is discounted using cost of equity and produces equity value directly."
    ),
)

c1, c2 = st.columns(2)
with c1:
    starting_fcf = st.number_input(
        "Trailing 12-month free cash flow ($ millions)",
        min_value=-1_000_000_000.0,
        max_value=1_000_000_000.0,
        value=2002.0,
        step=10.0,
        help="Enter the latest twelve months of free cash flow. Use a consistent FCFF or FCFE definition.",
    )
    annual_growth_pct = st.number_input(
        "Year 1–10 annual FCF growth (%)",
        min_value=-99.0,
        max_value=200.0,
        value=2.0,
        step=0.5,
    )
    terminal_growth_pct = st.number_input(
        "Terminal growth rate (%)",
        min_value=-20.0,
        max_value=20.0,
        value=2.0,
        step=0.25,
        help="Long-run perpetual growth after year 10. It must be below the discount rate.",
    )
with c2:
    discount_rate_pct = st.number_input(
        "Discount rate (%)",
        min_value=0.01,
        max_value=100.0,
        value=10.0,
        step=0.25,
        help="Use WACC for FCFF, or cost of equity for FCFE.",
    )
    default_shares = company["shares_m"] if company and company["shares_m"] else 0.0
    shares_m = st.number_input(
        "Shares outstanding (millions)",
        min_value=0.0,
        max_value=100_000_000_000.0,
        value=float(default_shares),
        step=10.0,
        help="Prefilled from Yahoo Finance when available. Check this figure and use diluted shares where possible.",
    )
    default_net_debt = company["net_debt_m"] if company and company["net_debt_m"] is not None else 0.0
    net_debt_m = st.number_input(
        "Net debt ($ millions)",
        min_value=-1_000_000_000_000.0,
        max_value=1_000_000_000_000.0,
        value=float(default_net_debt),
        step=100.0,
        help="Total debt minus cash and cash equivalents. Used only for FCFF.",
        disabled=(cash_flow_type == "FCFE (free cash flow to equity)"),
    )

st.caption(
    "For FCFF, net debt = total debt − cash and cash equivalents. A negative net-debt figure means net cash. "
    "Yahoo Finance values are estimates and should be checked against company filings."
)

calculate = st.button("Calculate intrinsic value", type="primary", use_container_width=True)

if calculate:
    growth = annual_growth_pct / 100
    terminal_growth = terminal_growth_pct / 100
    discount_rate = discount_rate_pct / 100

    try:
        if shares_m <= 0:
            raise ValueError("Enter shares outstanding. The app needs this to calculate intrinsic value per share.")
        if discount_rate <= terminal_growth:
            raise ValueError("Discount rate must be greater than terminal growth rate.")
        if starting_fcf == 0:
            st.warning("Your starting free cash flow is zero. Check the input before relying on the result.")

        results, forecast = run_dcf(
            starting_fcf_m=starting_fcf,
            annual_growth=growth,
            terminal_growth=terminal_growth,
            discount_rate=discount_rate,
            years=10,
            shares_m=shares_m,
            net_debt_m=net_debt_m,
            cash_flow_type=cash_flow_type,
        )

        st.session_state.dcf_results = results
        st.session_state.dcf_forecast = forecast
        st.session_state.dcf_inputs = {
            "growth": growth,
            "terminal_growth": terminal_growth,
            "discount_rate": discount_rate,
            "starting_fcf": starting_fcf,
            "shares_m": shares_m,
            "net_debt_m": net_debt_m,
            "cash_flow_type": cash_flow_type,
        }
    except ValueError as exc:
        st.error(str(exc))

# --- Results ---
if "dcf_results" in st.session_state:
    results = st.session_state.dcf_results
    forecast = st.session_state.dcf_forecast
    inputs = st.session_state.dcf_inputs

    st.divider()
    st.subheader("3. Valuation results")

    intrinsic = results["intrinsic_per_share"]
    market_price = company["price"] if company else None
    r1, r2, r3 = st.columns(3)
    r1.metric("Estimated intrinsic value / share", f"${intrinsic:,.2f}")
    if market_price is not None:
        upside = (intrinsic / market_price - 1) * 100 if market_price else float("nan")
        r2.metric("Latest closing share price", f"${market_price:,.2f}")
        r3.metric("Implied upside / downside", f"{upside:+.2f}%", delta=f"{upside:+.2f}%")
        if upside > 0:
            st.success("Based on these assumptions, estimated intrinsic value is above the latest closing price.")
        elif upside < 0:
            st.warning("Based on these assumptions, estimated intrinsic value is below the latest closing price.")
        else:
            st.info("The estimated intrinsic value equals the latest closing price.")
    else:
        r2.metric("Latest closing share price", "Not loaded")
        r3.metric("Implied upside / downside", "Unavailable")
        st.info("Load a ticker above to compare your estimate with the latest available closing price.")

    st.markdown("**Valuation breakdown (USD millions)**")
    b1, b2, b3 = st.columns(3)
    b1.metric("PV of years 1–10 FCF", f"${results['pv_explicit_m']:,.1f}M")
    b2.metric("PV of terminal value", f"${results['pv_terminal_m']:,.1f}M")
    b3.metric("Estimated enterprise value", f"${results['enterprise_value_m']:,.1f}M")
    if inputs["cash_flow_type"] == "FCFF (unlevered free cash flow)":
        st.caption(f"Equity value = enterprise value − net debt = ${results['equity_value_m']:,.1f}M.")
    else:
        st.caption(f"FCFE is an equity cash flow, so equity value equals the DCF value: ${results['equity_value_m']:,.1f}M.")

    with st.expander("View 10-year cash flow forecast"):
        st.dataframe(
            forecast.style.format({
                "Projected FCF ($M)": "${:,.2f}",
                "Discount factor": "{:.4f}",
                "Present value ($M)": "${:,.2f}",
            }),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "Download forecast as CSV",
            data=forecast.to_csv(index=False).encode("utf-8"),
            file_name=f"{st.session_state.loaded_symbol or 'stock'}_dcf_forecast.csv",
            mime="text/csv",
        )

    st.subheader("4. Sensitivity analysis")
    st.caption("Intrinsic value per share under different discount and terminal growth assumptions. The 10-year growth rate and other inputs remain unchanged.")
    discount_rates = sorted(set([
        max(0.01, inputs["discount_rate"] - 0.02),
        max(0.01, inputs["discount_rate"] - 0.01),
        inputs["discount_rate"],
        inputs["discount_rate"] + 0.01,
        inputs["discount_rate"] + 0.02,
    ]))
    terminal_rates = sorted(set([
        inputs["terminal_growth"] - 0.01,
        inputs["terminal_growth"],
        inputs["terminal_growth"] + 0.01,
        inputs["terminal_growth"] + 0.02,
    ]))
    sensitivity = pd.DataFrame(
        index=[f"{x*100:.2f}%" for x in discount_rates],
        columns=[f"{x*100:.2f}%" for x in terminal_rates],
        dtype=float,
    )
    for dr in discount_rates:
        for tg in terminal_rates:
            sensitivity.loc[f"{dr*100:.2f}%", f"{tg*100:.2f}%"] = sensitivity_value(
                inputs["starting_fcf"], inputs["growth"], tg, dr, 10,
                inputs["shares_m"], inputs["net_debt_m"], inputs["cash_flow_type"]
            )
    sensitivity.index.name = "Discount rate ↓ / Terminal growth →"
    st.dataframe(
        sensitivity.style.format("${:,.2f}", na_rep="—").highlight_max(axis=None),
        use_container_width=True,
    )

st.divider()
st.caption(
    "Model assumptions: ten-year explicit forecast; one constant annual FCF growth rate; "
    "Gordon Growth terminal value; annual discounting. This simplified model does not automatically "
    "forecast working capital, capital expenditure, taxes, dilution, or changes in capital structure."
)
st.caption("Data source: Yahoo Finance via yfinance. Not investment advice.")
