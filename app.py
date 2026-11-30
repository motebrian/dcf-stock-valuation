from __future__ import annotations

import time
from typing import Optional

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="DCF Model", page_icon="📊", layout="wide")

YEARS = 5
SCENARIOS = ["Bear", "Base", "Bull"]

# All assumption values are in percent, matching the app's input fields.
# These are neutral starting points for any ticker. Replace them with your own view for each company.
# Capex starts at the company's base-period capex ratio. Working-capital growth starts at zero.
GENERIC = {
    "Bear": {"growth": [5.0, 4.0, 4.0, 3.0, 3.0], "wacc": 11.0, "terminal": 2.0},
    "Base": {"growth": [10.0, 8.0, 7.0, 6.0, 5.0], "wacc": 9.5, "terminal": 2.5},
    "Bull": {"growth": [15.0, 12.0, 10.0, 8.0, 7.0], "wacc": 9.0, "terminal": 3.0},
}
NWC_GROWTH_DEFAULT = [0.0, 0.0, 0.0, 0.0, 0.0]


# ----------------------------- Statement helpers -----------------------------
def find_row(frame: pd.DataFrame, candidates: list[str]) -> Optional[pd.Series]:
    """Exact label match only, in the order given. Yahoo labels vary, so list the variants."""
    if frame is None or frame.empty:
        return None
    normalized = {str(idx).strip().lower(): idx for idx in frame.index}
    for candidate in candidates:
        key = candidate.lower()
        if key in normalized:
            return frame.loc[normalized[key]]
    return None


def ytd_columns(frame: pd.DataFrame, fiscal_year_end: Optional[pd.Timestamp]) -> list:
    """Quarter columns after the latest annual year-end (newest first), at most four."""
    if frame is None or frame.empty:
        return []
    cols = list(frame.columns)
    if fiscal_year_end is None:
        return cols[:4]
    return [c for c in cols if pd.Timestamp(c) > fiscal_year_end][:4]


def sum_columns(frame: pd.DataFrame, candidates: list[str], cols: list) -> Optional[float]:
    """Sum one row over the given columns. Returns None if the row or any value is missing. Raw units."""
    row = find_row(frame, candidates)
    if row is None or not cols:
        return None
    vals = pd.to_numeric(row.reindex(cols), errors="coerce")
    if vals.isna().any():
        return None
    return float(vals.sum())


def latest_value(frame: pd.DataFrame, candidates: list[str]) -> Optional[float]:
    row = find_row(frame, candidates)
    if row is None:
        return None
    vals = pd.to_numeric(row, errors="coerce").dropna()
    return float(vals.iloc[0]) if not vals.empty else None


def bridge_from_balance(balance: pd.DataFrame) -> tuple[Optional[float], Optional[float]]:
    """(total debt, cash & short-term investments) in raw units. Debt excludes leases unless labelled."""
    cash = latest_value(balance, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents", "Cash And Short Term Investments"])
    debt_current = latest_value(balance, ["Current Debt And Capital Lease Obligation", "Current Debt"])
    debt_long = latest_value(balance, ["Long Term Debt And Capital Lease Obligation", "Long Term Debt"])
    debt = None if debt_current is None and debt_long is None else (debt_current or 0) + (debt_long or 0)
    if debt is None:
        debt = latest_value(balance, ["Total Debt"])
    return debt, cash


def safe(fn, default):
    try:
        return fn()
    except Exception:
        return default


# ----------------------------- Data layer -----------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_company_data(symbol: str) -> dict:
    """
    Pull the latest reports through yfinance (unofficial Yahoo Finance interface).
    Base-year flows are the year to date: the sum of the quarters after the latest annual year-end.
    Balance-sheet items come from the latest quarter-end.
    """
    ticker = yf.Ticker(symbol)
    # Yahoo sometimes returns nothing for a valid ticker when it throttles requests, so retry before giving up.
    hist = None
    last_error = None
    for attempt in range(3):
        try:
            hist = ticker.history(period="1mo", auto_adjust=False)
            if hist is not None and not hist.empty and not hist["Close"].dropna().empty:
                break
        except Exception as exc:  # yfinance raises on rate limits and network errors
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(2 * (attempt + 1))
    if hist is None or hist.empty or hist["Close"].dropna().empty:
        detail = f" yfinance said: {last_error}." if last_error else ""
        raise ValueError(
            f"Yahoo Finance returned no price data for {symbol} after 3 attempts.{detail} "
            "If the ticker is correct, this is usually temporary throttling: wait a few minutes and fetch again. "
            "If it keeps happening, run `pip install -U yfinance` and check the ticker on finance.yahoo.com."
        )
    closes = hist["Close"].dropna()
    price = float(closes.iloc[-1])
    price_date = closes.index[-1].date().isoformat()

    info = safe(lambda: ticker.get_info(), {}) or {}
    annual_income = safe(lambda: ticker.income_stmt, pd.DataFrame())
    annual_cash = safe(lambda: ticker.cashflow, pd.DataFrame())
    annual_balance = safe(lambda: ticker.balance_sheet, pd.DataFrame())
    q_income = safe(lambda: ticker.quarterly_income_stmt, pd.DataFrame())
    q_cash = safe(lambda: ticker.quarterly_cashflow, pd.DataFrame())
    q_balance = safe(lambda: ticker.quarterly_balance_sheet, pd.DataFrame())

    fye = pd.Timestamp(annual_income.columns[0]) if annual_income is not None and not annual_income.empty else None
    inc_cols = ytd_columns(q_income, fye)
    n_q = len(inc_cols)
    if n_q > 0:
        cf_cols = ytd_columns(q_cash, fye)[:n_q]
        income_frame, cash_frame = q_income, q_cash
        income_cols, cash_cols = inc_cols, cf_cols
        balance_frame = q_balance
        period_label = f"Year to date: {n_q} reported quarter(s) after the {fye.date() if fye is not None else 'latest'} year-end"
        quarter_ends = [str(c)[:10] for c in inc_cols]
    else:
        # No quarterly data: fall back to the latest fiscal year.
        n_q = 4
        income_frame, cash_frame = annual_income, annual_cash
        income_cols = list(annual_income.columns[:1]) if annual_income is not None and not annual_income.empty else []
        cash_cols = list(annual_cash.columns[:1]) if annual_cash is not None and not annual_cash.empty else []
        balance_frame = annual_balance
        period_label = f"Latest fiscal year (quarterly statements unavailable): {fye.date() if fye is not None else 'n/a'}"
        quarter_ends = []

    missing: list[str] = []

    def flow(frame, cols, names, label, scale=1e6):
        value = sum_columns(frame, names, cols)
        if value is None:
            missing.append(label)
            return None
        return value / scale

    revenue = flow(income_frame, income_cols, ["Total Revenue", "Operating Revenue"], "revenue")
    ebitda = flow(income_frame, income_cols, ["EBITDA", "Normalized EBITDA"], "EBITDA")
    ebit = flow(income_frame, income_cols, ["EBIT", "Operating Income"], "EBIT")
    da = flow(cash_frame, cash_cols, ["Depreciation And Amortization", "Depreciation Amortization Depletion", "Depreciation"], "D&A (cash flow)")
    if da is None:
        da = flow(income_frame, income_cols, ["Reconciled Depreciation"], "D&A (income statement)")
    if ebitda is None and ebit is not None and da is not None:
        ebitda = ebit + da
        missing = [m for m in missing if m != "EBITDA"]
    if ebit is None and ebitda is not None and da is not None:
        ebit = ebitda - da
        missing = [m for m in missing if m != "EBIT"]
    pretax = flow(income_frame, income_cols, ["Pretax Income"], "pre-tax income")
    tax_current = flow(income_frame, income_cols, ["Current Tax Expense"], "current tax expense")
    tax_source = "current tax expense"
    if tax_current is None:
        tax_current = flow(income_frame, income_cols, ["Tax Provision"], "tax provision")
        tax_source = "tax provision (current tax not reported)"
    capex_raw = flow(cash_frame, cash_cols, ["Capital Expenditure", "Capital Expenditures"], "capital expenditure")
    capex = abs(capex_raw) if capex_raw is not None else None

    # Latest balance sheet (quarter-end when quarterly data exists).
    bal_latest = balance_frame.iloc[:, :1] if balance_frame is not None and not balance_frame.empty else pd.DataFrame()
    balance_date = str(bal_latest.columns[0])[:10] if not bal_latest.empty else ""
    current_assets = latest_value(bal_latest, ["Current Assets", "Total Current Assets"])
    current_liabs = latest_value(bal_latest, ["Current Liabilities", "Total Current Liabilities"])
    debt_raw, cash_raw = bridge_from_balance(bal_latest)
    nwc = None
    if current_assets is not None and current_liabs is not None:
        nwc = (current_assets - (cash_raw or 0.0) - current_liabs) / 1e6
    else:
        missing.append("operating working capital")
    if debt_raw is None:
        missing.append("total debt")
    if cash_raw is None:
        missing.append("cash and short-term investments")

    shares_raw = info.get("impliedSharesOutstanding")
    shares_source = "Yahoo implied shares"
    if not shares_raw:
        shares_raw = latest_value(bal_latest, ["Ordinary Shares Number", "Share Issued"])
        shares_source = "Balance sheet shares"
    if not shares_raw:
        shares_raw = info.get("sharesOutstanding")
        shares_source = "Yahoo basic shares (check dilution)"
    shares_m = float(shares_raw) / 1e6 if shares_raw else None
    if shares_m is None:
        missing.append("shares outstanding")

    return {
        "name": info.get("longName") or info.get("shortName") or symbol,
        "currency": info.get("currency") or "USD",
        "price": price,
        "price_date": price_date,
        "period_label": period_label,
        "quarter_ends": quarter_ends,
        "n_quarters": n_q,
        "fiscal_year_end": str(fye.date()) if fye is not None else "",
        "balance_date": balance_date,
        "ytd_revenue_m": revenue,
        "ytd_ebitda_m": ebitda,
        "ytd_da_m": da,
        "ytd_ebit_m": ebit,
        "ytd_pretax_m": pretax,
        "ytd_tax_m": tax_current,
        "tax_source": tax_source,
        "ytd_capex_m": capex,
        "nwc_m": nwc,
        "cash_m": None if cash_raw is None else cash_raw / 1e6,
        "debt_m": None if debt_raw is None else debt_raw / 1e6,
        "shares_m": shares_m,
        "shares_source": shares_source,
        "missing": missing,
    }


# ----------------------------- Model engine -----------------------------
def forecast_cash_flows(base_revenue_m: float, margin: float, da_pct: float, tax_rate: float,
                        growth: list[float], capex_pct: list[float], nwc0_m: float,
                        nwc_growth: list[float]) -> pd.DataFrame:
    """
    Mirrors the Alphabet workbook. Fractions, not percent.
    Revenue grows from the full-year base. EBIT = EBITDA - D&A. Taxes apply to EBIT.
    Working-capital balance grows at its own rate; the cash effect is the decrease in the balance.
    """
    rows = []
    revenue = base_revenue_m
    nwc = nwc0_m
    for t in range(YEARS):
        revenue = revenue * (1 + growth[t])
        ebitda = revenue * margin
        da = revenue * da_pct
        ebit = ebitda - da
        taxes = -ebit * tax_rate
        capex = -revenue * capex_pct[t]
        nwc_prev = nwc
        nwc = nwc_prev * (1 + nwc_growth[t])
        d_nwc = nwc_prev - nwc
        ufcf = ebit + taxes + da + capex + d_nwc
        rows.append({
            "Year": t + 1, "Revenue ($M)": revenue, "EBITDA ($M)": ebitda, "D&A ($M)": da,
            "EBIT ($M)": ebit, "Taxes ($M)": taxes, "Capex ($M)": capex,
            "Change in NWC ($M)": d_nwc, "Unlevered FCF ($M)": ufcf,
        })
    return pd.DataFrame(rows)


def value_company(fc: pd.DataFrame, wacc: float, terminal_g: float, mid_year: bool,
                  bridge: dict) -> dict:
    """Gordon Growth terminal value on Year-5 FCF, discounted with the same convention as the workbook."""
    timing = 0.5 if mid_year else 0.0
    years = np.arange(1, YEARS + 1)
    discount = 1 / (1 + wacc) ** (years - timing)
    ufcf = fc["Unlevered FCF ($M)"].to_numpy()
    pv_flows = float(np.sum(ufcf * discount))
    tv = ufcf[-1] * (1 + terminal_g) / (wacc - terminal_g)
    pv_tv = tv / (1 + wacc) ** (YEARS - timing)
    ev = pv_flows + pv_tv
    equity = ev + bridge["cash_m"] - bridge["debt_m"] - bridge["preferred_m"] + bridge["non_marketable_m"] + bridge["other_m"]
    return {
        "pv_flows_m": pv_flows, "terminal_value_m": tv, "pv_terminal_m": pv_tv,
        "enterprise_value_m": ev, "equity_value_m": equity,
        "per_share": equity / bridge["shares_m"],
        "terminal_share": pv_tv / ev if ev else float("nan"),
        "discount_factor": discount,
    }


def sensitivity_grid(fc: pd.DataFrame, wacc_pct: float, tg_pct: float, mid_year: bool, bridge: dict) -> pd.DataFrame:
    waccs = [wacc_pct + d for d in (-1.0, -0.5, 0.0, 0.5, 1.0)]
    tgs = [tg_pct + d for d in (-0.5, -0.25, 0.0, 0.25, 0.5)]
    grid = pd.DataFrame(index=[f"{w:.2f}%" for w in waccs], columns=[f"{g:.2f}%" for g in tgs], dtype=float)
    for w in waccs:
        for g in tgs:
            if w <= g:
                grid.loc[f"{w:.2f}%", f"{g:.2f}%"] = np.nan
            else:
                grid.loc[f"{w:.2f}%", f"{g:.2f}%"] = value_company(fc, w / 100, g / 100, mid_year, bridge)["per_share"]
    grid.index.name = "WACC ↓ / Terminal growth →"
    return grid


def money(value: float) -> str:
    return f"${value:,.2f}"


# ----------------------------- UI -----------------------------
st.session_state.setdefault("fetch_id", 0)
st.session_state.setdefault("company", None)
st.session_state.setdefault("loaded_ticker", None)

st.title("📊 DCF Model")
st.caption("Enter a ticker, fetch the latest reports, adjust the assumptions, and get intrinsic value estimates.")
st.warning("For research and educational use, not investment advice. Data comes from Yahoo Finance via yfinance, an unofficial interface. Check every input against the filings.")

with st.sidebar:
    st.header("Company")
    ticker_input = st.text_input("Ticker symbol", value="", placeholder="e.g. AAPL").strip().upper()
    if st.button("Fetch latest reports", type="primary", use_container_width=True):
        if not ticker_input:
            st.sidebar.error("Enter a ticker symbol.")
        else:
            try:
                with st.spinner(f"Retrieving {ticker_input} reports..."):
                    data = fetch_company_data(ticker_input)
                st.session_state.company = data
                st.session_state.loaded_ticker = ticker_input
                st.session_state.fetch_id += 1
                st.sidebar.success("Reports loaded. Inputs were refreshed from them.")
            except Exception as exc:
                st.session_state.company = None
                st.sidebar.error(str(exc))
    st.divider()
    st.caption("Market price is the latest available daily close, not a live quote.")

company = st.session_state.company
if not company or st.session_state.loaded_ticker != ticker_input:
    st.info("Enter a ticker in the sidebar and click Fetch latest reports.")
    st.stop()

fid = st.session_state.fetch_id
k = f"{fid}"  # widget keys change on each fetch, so inputs refresh with the new data


def fv(x, default: float = 0.0) -> float:
    return float(x) if x is not None else default


# Derived defaults from the reports
ytd_rev = fv(company["ytd_revenue_m"])
n_q = company["n_quarters"]
# Average base-period quarter times the quarters still to report.
default_remaining = ytd_rev / n_q * (4 - n_q) if n_q and n_q < 4 else 0.0

st.subheader(f"{company['name']} ({ticker_input})")
h1, h2, h3, h4 = st.columns(4)
h1.metric("Latest close", f"{company['price']:,.2f} {company['currency']}")
h2.metric("Price date", company["price_date"])
h3.metric("Balance sheet date", company["balance_date"] or "n/a")
h4.metric("Quarters in base year", f"{n_q} of 4")
st.caption(company["period_label"] + (f" · Quarters: {', '.join(company['quarter_ends'])}" if company["quarter_ends"] else ""))
if company["missing"]:
    st.warning("Not found in the reports, so enter these manually: " + ", ".join(company["missing"]) + ".")

# ---- 1. Base year ----
st.markdown("### 1. Base year (from the latest reports)")
st.info(f"Update these from the latest 10-Q or 10-K for {ticker_input}. Yahoo's figures are a starting point. "
        f"Base period: {company['period_label']}. Balance sheet date: {company['balance_date'] or 'n/a'}.")
b1, b2, b3 = st.columns(3)
with b1:
    in_rev = st.number_input("Revenue, base-period actuals ($M)", value=ytd_rev, step=100.0, key=f"{k}_rev")
    in_ebitda = st.number_input("EBITDA, base-period actuals ($M)", value=fv(company["ytd_ebitda_m"]), step=100.0, key=f"{k}_ebitda")
    in_da = st.number_input("Depreciation & amortization, base-period actuals ($M)", value=fv(company["ytd_da_m"]), step=100.0, key=f"{k}_da")
with b2:
    in_pretax = st.number_input("Pre-tax income, base period ($M)", value=fv(company["ytd_pretax_m"]), step=100.0, key=f"{k}_pretax")
    in_tax = st.number_input("Current tax expense, base period ($M)", value=fv(company["ytd_tax_m"]), step=100.0, key=f"{k}_tax",
                             help=f"Source: {company['tax_source']}.")
    in_capex = st.number_input("Capital expenditure, base period ($M)", min_value=0.0, value=fv(company["ytd_capex_m"]), step=100.0, key=f"{k}_capex")
with b3:
    in_remaining = st.number_input("Revenue still to be reported this fiscal year ($M)", min_value=0.0, value=default_remaining, step=1000.0, key=f"{k}_remaining",
                                   help="Estimate for the unreported quarter(s). Default is the average base-period quarter times the quarters left.")
    in_nwc = st.number_input("Operating working capital at balance sheet date ($M)", value=fv(company["nwc_m"]), step=100.0, key=f"{k}_nwc",
                             help="Current assets less cash and short-term investments, less current liabilities. Negative means the business is funded by suppliers and customers.")
    fy_base = in_rev + in_remaining
    st.metric("Full-year base revenue ($M)", f"{fy_base:,.0f}")

if in_rev <= 0:
    st.error("Base-period revenue must be positive.")
    st.stop()
margin = in_ebitda / in_rev
da_pct = in_da / in_rev
tax_rate = (in_tax / in_pretax) if in_pretax > 0 else 0.21
capex_ratio = in_capex / in_rev
r1, r2, r3, r4 = st.columns(4)
r1.metric("EBITDA margin", f"{margin*100:.2f}%")
r2.metric("D&A, % of revenue", f"{da_pct*100:.2f}%")
r3.metric("Tax rate", f"{tax_rate*100:.2f}%" + ("" if in_pretax > 0 else " (assumed 21%)"))
r4.metric("Capex, % of revenue (base period)", f"{capex_ratio*100:.2f}%")

# ---- 2. Equity bridge ----
st.markdown("### 2. Equity bridge")
st.info(f"Update these for {ticker_input} from its latest balance sheet and the notes to the report. "
        "Preferred stock, non-marketable securities and any other adjustments are not in the public feed, so enter them by hand.")
e1, e2, e3 = st.columns(3)
with e1:
    in_cash = st.number_input("Cash and short-term investments ($M)", value=fv(company["cash_m"]), step=100.0, key=f"{k}_cash")
    in_debt = st.number_input("Total debt ($M)", value=fv(company["debt_m"]), step=100.0, key=f"{k}_debt")
with e2:
    in_pref = st.number_input("Preferred stock ($M)", min_value=0.0, value=0.0, step=100.0, key=f"{k}_pref")
    in_nonmkt = st.number_input("Non-marketable securities ($M)", min_value=0.0, value=0.0, step=100.0, key=f"{k}_nonmkt",
                                help="Equity stakes not traded on an exchange, from the notes to the 10-Q or 10-K.")
with e3:
    in_other = st.number_input("Other equity adjustments ($M; + adds, − subtracts)", value=0.0, step=100.0, key=f"{k}_other")
    in_shares = st.number_input("Shares outstanding (millions)", min_value=0.0, value=fv(company["shares_m"]), step=10.0, key=f"{k}_shares",
                                help=f"Source: {company['shares_source']}.")
bridge = {"cash_m": in_cash, "debt_m": in_debt, "preferred_m": in_pref, "non_marketable_m": in_nonmkt,
          "other_m": in_other, "shares_m": in_shares}
if in_shares <= 0:
    st.error("Shares outstanding must be positive.")
    st.stop()

# ---- 3. Assumptions ----
st.markdown("### 3. Scenario assumptions")
st.warning(f"These are generic placeholders, not a forecast for {ticker_input}. Set growth, capex, working-capital growth, "
           "WACC and terminal growth for each scenario from your own view of the company before you rely on the results.")
st.caption("Edit the table directly. Growth applies to revenue. Capex and working-capital growth are percentages.")
assumptions = {
    s: {"growth": GENERIC[s]["growth"], "capex": [capex_ratio * 100] * YEARS,
        "nwc": NWC_GROWTH_DEFAULT, "wacc": GENERIC[s]["wacc"], "terminal": GENERIC[s]["terminal"]}
    for s in SCENARIOS
}

table = {}
for s in SCENARIOS:
    table[f"Revenue growth {s} (%)"] = assumptions[s]["growth"]
for s in SCENARIOS:
    table[f"Capex {s} (% of revenue)"] = assumptions[s]["capex"]
for s in SCENARIOS:
    table[f"Working capital growth {s} (%)"] = assumptions[s]["nwc"]
year_df = pd.DataFrame(table, index=[f"Year {i}" for i in range(1, YEARS + 1)])
edited_years = st.data_editor(year_df, use_container_width=True, key=f"{k}_years")

rate_df = pd.DataFrame({
    "WACC (%)": [assumptions[s]["wacc"] for s in SCENARIOS],
    "Terminal growth (%)": [assumptions[s]["terminal"] for s in SCENARIOS],
}, index=SCENARIOS)
edited_rates = st.data_editor(rate_df, use_container_width=True, key=f"{k}_rates")
mid_year = st.checkbox("Mid-year discounting convention", value=True, key=f"{k}_mid",
                       help="Discounts cash flows and the terminal value at t − 0.5. The workbook uses this.")

# ---- 4. Results ----
st.markdown("### 4. Valuation")
confirmed = st.checkbox(
    "I have checked the base year, equity bridge and scenario assumptions against the latest report for this company",
    key=f"{k}_confirmed")
if not confirmed:
    st.warning("Results are provisional. Check the inputs in sections 1 to 3, then tick the box above.")
results = {}
forecasts = {}
for s in SCENARIOS:
    wacc = float(edited_rates.loc[s, "WACC (%)"])
    tg = float(edited_rates.loc[s, "Terminal growth (%)"])
    if wacc <= tg:
        st.error(f"{s}: WACC must be greater than terminal growth.")
        continue
    fc = forecast_cash_flows(
        fy_base, margin, da_pct, tax_rate,
        [x / 100 for x in edited_years[f"Revenue growth {s} (%)"].astype(float)],
        [x / 100 for x in edited_years[f"Capex {s} (% of revenue)"].astype(float)],
        in_nwc,
        [x / 100 for x in edited_years[f"Working capital growth {s} (%)"].astype(float)],
    )
    val = value_company(fc, wacc / 100, tg / 100, mid_year, bridge)
    forecasts[s] = fc
    results[s] = {**val, "wacc": wacc, "terminal": tg}

if results:
    summary = pd.DataFrame([{
        "Scenario": s,
        "Enterprise value ($M)": results[s]["enterprise_value_m"],
        "Equity value ($M)": results[s]["equity_value_m"],
        "Value per share": results[s]["per_share"],
        "vs latest close": results[s]["per_share"] / company["price"] - 1,
        "Terminal value share of EV": results[s]["terminal_share"],
    } for s in results])
    st.dataframe(summary.style.format({
        "Enterprise value ($M)": "{:,.0f}", "Equity value ($M)": "{:,.0f}",
        "Value per share": "${:,.2f}", "vs latest close": "{:+.1%}", "Terminal value share of EV": "{:.0%}",
    }), use_container_width=True, hide_index=True)
    bar = px.bar(summary, x="Scenario", y="Value per share", color="Scenario", title="Value per share by scenario")
    bar.add_hline(y=company["price"], line_dash="dash", annotation_text="Latest close")
    st.plotly_chart(bar, use_container_width=True)

    if "Base" in results:
        base = results["Base"]
        st.markdown("**Base case forecast ($M)**")
        base_fc = forecasts["Base"].copy()
        base_fc["Discount factor"] = base["discount_factor"]
        base_fc["Present value ($M)"] = base_fc["Unlevered FCF ($M)"] * base["discount_factor"]
        st.dataframe(base_fc.style.format({c: "{:,.1f}" for c in base_fc.columns if c not in ("Year", "Discount factor")}
                                          | {"Discount factor": "{:.4f}"}),
                     use_container_width=True, hide_index=True)
        st.caption(f"Terminal value at Year 5: ${base['terminal_value_m']:,.0f}M. PV of terminal value: ${base['pv_terminal_m']:,.0f}M. "
                   f"PV of forecast cash flows: ${base['pv_flows_m']:,.0f}M.")
        if base["terminal_share"] > 0.75:
            st.warning("Most of the value sits in the terminal value. Small changes to WACC or terminal growth move the answer a lot.")
        if float(edited_years["Capex Base (% of revenue)"].iloc[-1]) < da_pct * 100:
            st.warning("Terminal-year capex is below D&A. The terminal value assumes growth without enough reinvestment.")
        st.markdown("**Base case sensitivity: value per share**")
        st.dataframe(sensitivity_grid(forecasts["Base"], base["wacc"], base["terminal"], mid_year, bridge)
                     .style.format("${:,.2f}", na_rep="—"), use_container_width=True)

    all_fc = pd.concat([f.assign(Scenario=s) for s, f in forecasts.items()])
    st.download_button("Download forecasts (CSV)", all_fc.to_csv(index=False).encode(),
                       file_name=f"{ticker_input}_dcf_forecasts.csv", mime="text/csv")

# ---- 5. Method ----
st.markdown("### 5. Method and limits")
st.markdown("""
**Base period.** Flows are the sum of the quarters reported since the latest annual year-end. Revenue for the forecast is the base-period revenue plus the estimate for the rest of the fiscal year. Margins, D&A and tax come from base-period ratios, as in the Alphabet workbook.

**Forecast.** Revenue grows at each scenario's rate. EBITDA and D&A are fixed percentages of revenue. Taxes apply to EBIT. Capex is a percentage of revenue. The working-capital balance grows at its own rate, and the cash effect is the decrease in that balance.

**Valuation.** Five years of unlevered cash flow are followed by a Gordon Growth terminal value on Year 5. The default uses the mid-year convention. Equity value = enterprise value + cash − debt − preferred + non-marketable securities + other adjustments. Value per share = equity value ÷ shares.

**Limits.** Yahoo fields vary by ticker and period, so check every auto-filled value. Preferred stock, non-marketable securities and the remaining-year revenue estimate are not in the public feed and are entered by hand. Operating leases, minority interests and stock-based compensation are not adjusted. The model does not produce a forecast on its own. Its output is only as good as the assumptions.
""")
st.divider()
st.caption("DCF Model · Open-source starter project · Verify source data and assumptions before making investment decisions.")
