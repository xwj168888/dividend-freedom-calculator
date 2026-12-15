"""US stock & ETF data provider via yfinance with rate limiting and SQLite caching."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import numpy as np
import pandas as pd
import yfinance as yf

import config
from data_providers.rate_limiter import TokenBucketRateLimiter, retry_on_rate_limit
from db.dao import MarketDataDAO, SettingsDAO, to_float

logger = logging.getLogger(__name__)


def _compute_max_drawdown_pct(series: pd.Series) -> float | None:
    """Compute positive percentage peak-to-trough max drawdown on a non-empty price series."""
    clean = series.dropna().astype(float)
    if len(clean) < 20:
        return None
    running_max = clean.cummax()
    dd = (clean / running_max - 1.0) * 100.0
    mdd = float(-dd.min())
    return round(max(0.0, mdd), 2)


def _compute_cagr_over_days(closes: pd.Series, target_days: int) -> float | None:
    """Compute annualized return (CAGR %) over approximately `target_days` calendar days."""
    clean = closes.dropna().astype(float)
    if len(clean) < 30:
        return None
    end_idx = clean.index[-1]
    end_price = float(clean.iloc[-1])
    if end_price <= 0:
        return None

    target_start = end_idx - pd.Timedelta(days=target_days)
    # Require history spanning at least 85% of target window
    earliest_idx = clean.index[0]
    actual_span_days = (end_idx - earliest_idx).days
    if actual_span_days < int(target_days * 0.85):
        return None

    sub = clean[clean.index >= target_start]
    if sub.empty:
        return None
    start_idx = sub.index[0]
    start_price = float(sub.iloc[0])
    years = max(0.25, (end_idx - start_idx).days / 365.25)
    if start_price <= 0:
        return None
    cagr = ((end_price / start_price) ** (1.0 / years) - 1.0) * 100.0
    return round(float(cagr), 2)


def _compute_statement_cagr(
    df: pd.DataFrame | None, row_candidates: list[str]
) -> float | None:
    """Extract multi-year CAGR (%) from an annual financial statement DataFrame."""
    if df is None or df.empty:
        return None
    for row_name in row_candidates:
        if row_name not in df.index:
            continue
        series = pd.to_numeric(df.loc[row_name], errors="coerce").dropna()
        if len(series) < 2:
            continue
        # yfinance columns are typically newest -> oldest; sort ascending by column timestamp
        try:
            series = series.sort_index(ascending=True)
        except Exception:
            series = series.iloc[::-1]

        start_val = float(series.iloc[0])
        end_val = float(series.iloc[-1])
        if start_val <= 0 or end_val <= 0:
            continue

        # Estimate years between first and last column
        try:
            years = max(1.0, (series.index[-1] - series.index[0]).days / 365.25)
        except Exception:
            years = float(len(series) - 1)

        cagr = ((end_val / start_val) ** (1.0 / years) - 1.0) * 100.0
        if not math.isnan(cagr) and not math.isinf(cagr):
            return round(float(cagr), 2)
    return None


def _extract_latest_statement_value(
    df: pd.DataFrame | None, row_candidates: list[str]
) -> float | None:
    """Return most recent non-null numeric value for the first matching statement line."""
    if df is None or df.empty:
        return None
    cols = list(df.columns)
    try:
        cols = sorted(cols, reverse=True)
    except Exception:
        pass
    for row_name in row_candidates:
        if row_name not in df.index:
            continue
        for c in cols:
            val = to_float(df.loc[row_name, c])
            if val is not None:
                return val
    return None


class USYFinanceClient:
    """Fetches US dividend, growth, and ETF data via yfinance and persists to SQLite cache."""

    def __init__(
        self,
        dao: MarketDataDAO,
        calls_per_minute: float = 45.0,
        settings_dao: SettingsDAO | None = None,
    ) -> None:
        self.dao = dao
        self.settings_dao = settings_dao or SettingsDAO(dao.db)
        self.limiter = TokenBucketRateLimiter(calls_per_minute=calls_per_minute, burst=4)

    def get_pool_symbols(
        self, pool_name: str = "dividend_aristocrats_core"
    ) -> list[str]:
        """Return US dividend scan universe merged with user's custom tickers."""
        if pool_name == "dividend_aristocrats_sp500":
            base = list(config.US_SP500_ARISTOCRATS_POOL)
        else:
            base = list(config.US_DIVIDEND_ARISTOCRATS_CORE)
        custom = self.settings_dao.get_custom_tickers("US")
        return list(dict.fromkeys(base + [c.upper().strip() for c in custom if c]))

    def get_growth_pool_symbols(self) -> list[str]:
        """Return US quality growth stock universe merged with custom growth tickers."""
        custom = self.settings_dao.get_custom_tickers("US_GROWTH")
        return list(
            dict.fromkeys(
                list(config.US_QUALITY_GROWTH_POOL)
                + [c.upper().strip() for c in custom if c]
            )
        )

    def get_etf_pool_symbols(self) -> list[str]:
        """Return US core ETF universe merged with custom ETF tickers."""
        custom = self.settings_dao.get_custom_tickers("US_ETF")
        return list(
            dict.fromkeys(
                list(config.US_CORE_ETF_POOL)
                + [c.upper().strip() for c in custom if c]
            )
        )

    @retry_on_rate_limit(max_retries=3, base_delay=2.0, quota_cooldown=15.0)
    def _fetch_ticker_bundle(
        self, symbol: str, include_extended: bool = False
    ) -> dict[str, Any]:
        self.limiter.acquire()
        ticker = yf.Ticker(symbol)
        period = "5y" if include_extended else "1y"
        hist = ticker.history(period=period)
        if (hist is None or hist.empty) and period == "5y":
            hist = ticker.history(period="1y")
        divs = ticker.dividends
        info = getattr(ticker, "info", None) or {}

        financials = None
        cashflow = None
        balance_sheet = None
        if include_extended and str(info.get("quoteType") or "").upper() != "ETF":
            for attr_name in ("financials", "cashflow", "balance_sheet"):
                try:
                    stmt = getattr(ticker, attr_name, None)
                    if attr_name == "financials":
                        financials = stmt
                    elif attr_name == "cashflow":
                        cashflow = stmt
                    else:
                        balance_sheet = stmt
                except Exception as exc:
                    logger.debug("Optional statement %s failed for %s: %s", attr_name, symbol, exc)

        return {
            "info": info,
            "hist": hist,
            "divs": divs,
            "financials": financials,
            "cashflow": cashflow,
            "balance_sheet": balance_sheet,
        }

    @staticmethod
    def _extract_price_and_risk_metrics(
        hist: pd.DataFrame, info: dict[str, Any], include_extended: bool = False
    ) -> dict[str, Any]:
        close_price: float | None = None
        trade_date = datetime.now().strftime("%Y-%m-%d")
        ann_vol: float | None = None
        mdd_1y: float | None = None
        mdd_3y: float | None = None
        ret_1y: float | None = None
        ret_3y: float | None = None
        ret_5y: float | None = None
        sharpe_3y: float | None = None
        pct_3y: float | None = None

        if hist is not None and not hist.empty and "Close" in hist.columns:
            closes = hist["Close"].dropna().astype(float)
            if not closes.empty:
                close_price = to_float(closes.iloc[-1])
                trade_date = str(closes.index[-1])[:10]

                end_ts = closes.index[-1]
                closes_1y = closes[closes.index >= end_ts - pd.Timedelta(days=366)]
                if len(closes_1y) >= 30:
                    rets_1y = np.log(closes_1y / closes_1y.shift(1)).dropna()
                    if not rets_1y.empty:
                        ann_vol = round(float(rets_1y.std(ddof=1) * math.sqrt(252.0) * 100.0), 2)
                    mdd_1y = _compute_max_drawdown_pct(closes_1y)

                if include_extended:
                    closes_3y = closes[closes.index >= end_ts - pd.Timedelta(days=365 * 3 + 5)]
                    mdd_3y = _compute_max_drawdown_pct(closes_3y)
                    ret_1y = _compute_cagr_over_days(closes, 365)
                    ret_3y = _compute_cagr_over_days(closes, 365 * 3)
                    ret_5y = _compute_cagr_over_days(closes, 365 * 5)

                    if ret_3y is not None and len(closes_3y) >= 200:
                        rets_3y = np.log(closes_3y / closes_3y.shift(1)).dropna()
                        vol_3y = float(rets_3y.std(ddof=1) * math.sqrt(252.0) * 100.0) if not rets_3y.empty else 0.0
                        if vol_3y > 0.5:
                            sharpe_3y = round((ret_3y - 4.0) / vol_3y, 2)

                    if len(closes_3y) >= 60 and close_price is not None:
                        c_min = float(closes_3y.min())
                        c_max = float(closes_3y.max())
                        if c_max > c_min:
                            pct_val = (close_price - c_min) / (c_max - c_min) * 100.0
                            pct_3y = round(min(100.0, max(0.0, pct_val)), 1)

        if close_price is None:
            close_price = to_float(
                info.get("currentPrice")
                or info.get("regularMarketPrice")
                or info.get("previousClose")
                or info.get("navPrice")
            )

        return {
            "close_price": close_price,
            "trade_date": trade_date,
            "annual_volatility": ann_vol,
            "max_drawdown_1y": mdd_1y,
            "max_drawdown_3y": mdd_3y,
            "return_1y_cagr": ret_1y,
            "return_3y_cagr": ret_3y,
            "return_5y_cagr": ret_5y,
            "sharpe_ratio_3y": sharpe_3y,
            "price_percentile_3y": pct_3y,
        }

    def _sync_single(self, symbol: str, include_extended: bool = False) -> None:
        sym = symbol.upper().strip()
        bundle = self._fetch_ticker_bundle(sym, include_extended=include_extended)
        info: dict[str, Any] = bundle["info"]
        hist: pd.DataFrame = bundle["hist"]
        divs: pd.Series = bundle["divs"]
        financials: pd.DataFrame | None = bundle["financials"]
        cashflow: pd.DataFrame | None = bundle["cashflow"]
        balance_sheet: pd.DataFrame | None = bundle["balance_sheet"]

        pm = self._extract_price_and_risk_metrics(hist, info, include_extended=include_extended)
        close_price = pm["close_price"]

        quote_type = str(info.get("quoteType") or "").upper()
        is_etf = 1 if quote_type == "ETF" else 0
        name = str(info.get("shortName") or info.get("longName") or sym)
        sector = str(info.get("sector") or ("ETF" if is_etf else "Other"))
        industry = str(info.get("industry") or ("Core ETF" if is_etf else "Other"))

        self.dao.upsert_stocks_meta(
            [
                {
                    "market": "US",
                    "symbol": sym,
                    "name": name,
                    "industry": industry,
                    "sector": sector,
                    "area": str(info.get("country") or "United States"),
                    "list_date": "",
                    "currency": str(info.get("currency") or "USD"),
                    "is_etf": is_etf,
                }
            ]
        )

        # Dividend history & trailing 365-day yield calculation
        div_rows: list[dict[str, Any]] = []
        ttm_div_sum = 0.0
        if divs is not None and not divs.empty:
            cutoff_ts = pd.Timestamp.now(tz=divs.index.tz) - pd.Timedelta(days=365)
            ten_yr_ts = pd.Timestamp.now(tz=divs.index.tz) - pd.Timedelta(days=365 * 10)
            recent_divs = divs[divs.index >= ten_yr_ts]
            for dt_idx, val in recent_divs.items():
                amt = to_float(val)
                if amt is None or amt <= 0:
                    continue
                date_str = str(dt_idx)[:10]
                if dt_idx >= cutoff_ts:
                    ttm_div_sum += amt
                div_rows.append(
                    {
                        "fiscal_year": date_str[:4],
                        "end_date": date_str,
                        "ann_date": "",
                        "ex_date": date_str,
                        "pay_date": date_str,
                        "div_proc": "实施",
                        "cash_div_pre_tax": amt,
                        "stk_div": 0.0,
                    }
                )
        self.dao.replace_dividend_history("US", sym, div_rows)

        dv_ttm: float | None = None
        if close_price and close_price > 0 and ttm_div_sum > 0:
            dv_ttm = round((ttm_div_sum / close_price) * 100.0, 4)
        else:
            raw_yield = to_float(info.get("dividendYield"))
            if raw_yield is not None:
                dv_ttm = raw_yield * 100.0 if raw_yield < 0.25 else raw_yield
            elif is_etf:
                etf_yield = to_float(info.get("yield"))
                if etf_yield is not None:
                    dv_ttm = round(etf_yield * 100.0 if etf_yield < 0.25 else etf_yield, 4)

        pe_ttm = to_float(info.get("trailingPE"))
        pb = to_float(info.get("priceToBook"))
        total_mv = to_float(info.get("marketCap")) or to_float(info.get("totalAssets"))

        # Guard against yfinance BRK-B dual-class PB anomaly (priceToBook ~ 0.001)
        if pb is None or pb < 0.05:
            equity = _extract_latest_statement_value(
                balance_sheet,
                ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
            )
            if total_mv and equity and equity > 0:
                pb = round(total_mv / equity, 2)
            elif sym == "BRK-B" and pb is not None and pb < 0.05:
                pb = round(pb * 1500.0, 2)

        peg_ratio = to_float(info.get("pegRatio"))
        if peg_ratio is None:
            peg_ratio = to_float(info.get("trailingPegRatio"))

        expense_ratio: float | None = None
        if is_etf:
            net_exp = to_float(info.get("netExpenseRatio"))
            if net_exp is not None:
                expense_ratio = round(net_exp, 3)
            else:
                ann_exp = to_float(info.get("annualReportExpenseRatio"))
                if ann_exp is not None:
                    expense_ratio = round(ann_exp * 100.0 if ann_exp < 0.1 else ann_exp, 3)

        self.dao.upsert_market_quotes(
            [
                {
                    "market": "US",
                    "symbol": sym,
                    "trade_date": pm["trade_date"],
                    "close_price": close_price,
                    "pe_ttm": pe_ttm,
                    "pb": pb,
                    "dv_ttm": dv_ttm,
                    "total_mv": total_mv,
                    "annual_volatility": pm["annual_volatility"],
                    "peg_ratio": peg_ratio,
                    "expense_ratio": expense_ratio,
                    "max_drawdown_1y": pm["max_drawdown_1y"],
                    "max_drawdown_3y": pm["max_drawdown_3y"],
                    "return_1y_cagr": pm["return_1y_cagr"],
                    "return_3y_cagr": pm["return_3y_cagr"],
                    "return_5y_cagr": pm["return_5y_cagr"],
                    "sharpe_ratio_3y": pm["sharpe_ratio_3y"],
                    "price_percentile_3y": pm["price_percentile_3y"],
                }
            ]
        )

        # Financials snapshot
        raw_roe = to_float(info.get("returnOnEquity"))
        roe_pct = raw_roe * 100.0 if raw_roe is not None else None

        raw_payout = to_float(info.get("payoutRatio"))
        payout_pct = (
            raw_payout * 100.0 if (raw_payout is not None and raw_payout <= 5.0) else raw_payout
        )

        raw_rev_g = to_float(info.get("revenueGrowth"))
        rev_g_pct = raw_rev_g * 100.0 if raw_rev_g is not None else None

        raw_earn_g = to_float(info.get("earningsGrowth"))
        earn_g_pct = raw_earn_g * 100.0 if raw_earn_g is not None else None

        dte = to_float(info.get("debtToEquity"))
        eps = to_float(info.get("trailingEps"))
        fcf = to_float(info.get("freeCashflow"))
        ocf = to_float(info.get("operatingCashflow"))

        rev_cagr: float | None = None
        fcf_cagr: float | None = None
        roic_pct: float | None = None
        buyback_yield: float | None = None
        shareholder_yield: float | None = None

        if include_extended and not is_etf:
            rev_cagr = _compute_statement_cagr(
                financials, ["Total Revenue", "Operating Revenue"]
            )
            if rev_cagr is None:
                rev_cagr = round(rev_g_pct, 2) if rev_g_pct is not None else None

            fcf_cagr = _compute_statement_cagr(cashflow, ["Free Cash Flow"])
            if fcf_cagr is None and cashflow is not None and not cashflow.empty:
                # Try OCF + CapEx fallback
                if "Operating Cash Flow" in cashflow.index and "Capital Expenditure" in cashflow.index:
                    fcf_series = pd.to_numeric(cashflow.loc["Operating Cash Flow"], errors="coerce") + pd.to_numeric(
                        cashflow.loc["Capital Expenditure"], errors="coerce"
                    )
                    tmp_df = pd.DataFrame([fcf_series], index=["FCF"])
                    fcf_cagr = _compute_statement_cagr(tmp_df, ["FCF"])

            if fcf is None:
                fcf = _extract_latest_statement_value(cashflow, ["Free Cash Flow"])
            if ocf is None:
                ocf = _extract_latest_statement_value(
                    cashflow, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]
                )

            # ROIC estimate = EBIT * (1 - 0.21) / (Total Debt + Stockholders Equity - Cash)
            ebit = _extract_latest_statement_value(financials, ["EBIT", "Operating Income"])
            equity = _extract_latest_statement_value(
                balance_sheet, ["Stockholders Equity", "Common Stock Equity"]
            )
            total_debt = _extract_latest_statement_value(balance_sheet, ["Total Debt"]) or 0.0
            cash_equiv = _extract_latest_statement_value(
                balance_sheet,
                ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
            ) or 0.0
            if ebit is not None and equity is not None:
                invested_cap = total_debt + equity - cash_equiv
                if invested_cap > 0:
                    roic_pct = round((ebit * 0.79 / invested_cap) * 100.0, 2)

            # Net buyback yield from latest annual cashflow
            net_issuance = _extract_latest_statement_value(cashflow, ["Net Common Stock Issuance"])
            repurchase = _extract_latest_statement_value(
                cashflow, ["Repurchase Of Capital Stock", "Common Stock Payments"]
            )
            buyback_val = 0.0
            if net_issuance is not None and net_issuance < 0:
                buyback_val = -net_issuance
            elif repurchase is not None:
                buyback_val = abs(repurchase)

            if total_mv and total_mv > 0 and buyback_val > 0:
                buyback_yield = round(min(25.0, (buyback_val / total_mv) * 100.0), 2)
            else:
                buyback_yield = 0.0

            shareholder_yield = round((dv_ttm or 0.0) + buyback_yield, 2)

        period = f"{datetime.now().year}TTM"
        self.dao.upsert_financials(
            [
                {
                    "market": "US",
                    "symbol": sym,
                    "report_period": period,
                    "roe": roe_pct,
                    "roic": roic_pct,
                    "netprofit_yoy": earn_g_pct,
                    "revenue_yoy": rev_g_pct,
                    "revenue_cagr": rev_cagr,
                    "fcf_cagr": fcf_cagr,
                    "debt_to_assets": None,
                    "debt_to_equity": dte,
                    "eps": eps,
                    "ocfps": None,
                    "free_cashflow": fcf,
                    "operating_cashflow": ocf,
                    "capex": None,
                    "payout_ratio": payout_pct,
                    "buyback_yield": buyback_yield,
                    "shareholder_yield": shareholder_yield,
                }
            ]
        )

    def sync_symbols(
        self,
        symbols: list[str],
        force_refresh: bool = False,
        cache_ttl_days: int = config.US_CACHE_TTL_DAYS,
        progress_callback: Callable[[int, int, str, str], None] | None = None,
    ) -> dict[str, Any]:
        """Incrementally sync US dividend tickers into SQLite cache."""
        norm_symbols = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
        if force_refresh:
            to_sync = norm_symbols
        else:
            stale_quotes = set(
                self.dao.get_stale_symbols("US", norm_symbols, "market_quotes_cache", cache_ttl_days)
            )
            stale_divs = set(
                self.dao.get_stale_symbols("US", norm_symbols, "dividend_history_cache", cache_ttl_days)
            )
            to_sync = [s for s in norm_symbols if (s in stale_quotes or s in stale_divs)]

        total = len(to_sync)
        synced = 0
        errors: list[dict[str, str]] = []

        for idx, sym in enumerate(to_sync, start=1):
            if progress_callback:
                progress_callback(idx, total, sym, f"正在同步美股 {sym} ({idx}/{total})")
            try:
                self._sync_single(sym, include_extended=False)
                synced += 1
            except Exception as exc:
                logger.warning("Failed sync for US %s: %s", sym, exc)
                errors.append({"symbol": sym, "error": str(exc)})

        return {
            "requested": len(norm_symbols),
            "stale": total,
            "synced": synced,
            "cached_skipped": len(norm_symbols) - total,
            "errors": errors,
        }

    def sync_extended_symbols(
        self,
        symbols: list[str],
        force_refresh: bool = False,
        cache_ttl_days: int = config.US_CACHE_TTL_DAYS,
        progress_callback: Callable[[int, int, str, str], None] | None = None,
    ) -> dict[str, Any]:
        """Incrementally sync 5Y history, growth CAGRs, buyback yield, and ETF metrics."""
        norm_symbols = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
        if force_refresh:
            to_sync = norm_symbols
        else:
            stale_quotes = set(
                self.dao.get_stale_symbols("US", norm_symbols, "market_quotes_cache", cache_ttl_days)
            )
            # Also sync symbols that only have basic cache and lack extended 3Y metrics
            q_df = self.dao.get_market_quotes("US", norm_symbols)
            has_ext_syms = set()
            if not q_df.empty and "return_3y_cagr" in q_df.columns:
                ext_ok = q_df[q_df["return_3y_cagr"].notna() | q_df["max_drawdown_3y"].notna()]
                has_ext_syms = set(ext_ok["symbol"].astype(str).str.upper().tolist())

            to_sync = [
                s for s in norm_symbols if (s in stale_quotes or s not in has_ext_syms)
            ]

        total = len(to_sync)
        synced = 0
        errors: list[dict[str, str]] = []

        for idx, sym in enumerate(to_sync, start=1):
            if progress_callback:
                progress_callback(idx, total, sym, f"正在同步美股成长/ETF扩展数据 {sym} ({idx}/{total})")
            try:
                self._sync_single(sym, include_extended=True)
                synced += 1
            except Exception as exc:
                logger.warning("Failed extended sync for US %s: %s", sym, exc)
                errors.append({"symbol": sym, "error": str(exc)})

        return {
            "requested": len(norm_symbols),
            "stale": total,
            "synced": synced,
            "cached_skipped": len(norm_symbols) - total,
            "errors": errors,
        }

    def sync_single_stock(self, symbol: str, force_refresh: bool = True) -> str:
        """Sync a single US ticker (with extended metrics)."""
        sym = symbol.upper().strip()
        if not sym:
            raise ValueError("Invalid US ticker symbol")
        self.sync_extended_symbols([sym], force_refresh=force_refresh)
        return sym
