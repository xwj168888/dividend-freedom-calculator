"""Multi-factor long-term dividend & low-volatility screening and scoring engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

import config
from db.dao import MarketDataDAO, to_float


@dataclass
class ScreenerResult:
    """Structured output of the dividend screener."""

    market: str
    passed_df: pd.DataFrame
    all_df: pd.DataFrame
    summary: dict[str, Any]


def _clip_score(value: float) -> float:
    return round(float(min(100.0, max(0.0, value))), 1)


def _linear_scale(
    val: float | None, low: float, high: float, default: float = 40.0
) -> float:
    if val is None or np.isnan(val):
        return default
    if high == low:
        return 50.0
    ratio = (float(val) - low) / (high - low)
    return _clip_score(ratio * 100.0)


def _inverse_scale(
    val: float | None, best_low: float, worst_high: float, default: float = 45.0
) -> float:
    if val is None or np.isnan(val):
        return default
    if worst_high == best_low:
        return 50.0
    ratio = (worst_high - float(val)) / (worst_high - best_low)
    return _clip_score(ratio * 100.0)


class DividendScreener:
    """Screens and scores CN and US stocks for long-term dividend & low-volatility quality."""

    def __init__(self, dao: MarketDataDAO) -> None:
        self.dao = dao

    @staticmethod
    def _compute_dividend_metrics(
        div_df: pd.DataFrame,
        close_price: float | None,
        market: str,
        dv_ttm_quote: float | None,
    ) -> dict[str, Any]:
        current_year = datetime.now().year
        if div_df.empty:
            return {
                "consecutive_div_years": 0,
                "div_cagr_3y": None,
                "div_cagr_5y": None,
                "ttm_dps": (
                    (close_price * dv_ttm_quote / 100.0)
                    if (close_price and dv_ttm_quote)
                    else 0.0
                ),
                "dividend_yield_ttm": dv_ttm_quote,
                "annual_div_map": {},
                "latest_annual_dps": None,
            }

        df = div_df.copy()
        if market == "CN" and "div_proc" in df.columns:
            implemented = df[df["div_proc"].fillna("") == "实施"]
            if not implemented.empty:
                df = implemented

        df["cash_div_pre_tax"] = pd.to_numeric(df["cash_div_pre_tax"], errors="coerce").fillna(0.0)
        df = df[df["cash_div_pre_tax"] > 0]
        if df.empty:
            return {
                "consecutive_div_years": 0,
                "div_cagr_3y": None,
                "div_cagr_5y": None,
                "ttm_dps": 0.0,
                "dividend_yield_ttm": dv_ttm_quote,
                "annual_div_map": {},
                "latest_annual_dps": None,
            }

        # Aggregate annual DPS by fiscal_year
        df["year_int"] = pd.to_numeric(df["fiscal_year"], errors="coerce")
        valid_yr = df.dropna(subset=["year_int"]).copy()
        valid_yr["year_int"] = valid_yr["year_int"].astype(int)
        annual_series = valid_yr.groupby("year_int")["cash_div_pre_tax"].sum().sort_index()
        annual_map = {int(k): float(v) for k, v in annual_series.items() if v > 0}

        # Consecutive dividend years counting backwards from current_year or current_year - 1
        consec = 0
        if current_year in annual_map:
            start_yr = current_year
        elif (current_year - 1) in annual_map:
            start_yr = current_year - 1
        elif (current_year - 2) in annual_map and datetime.now().month <= 6:
            start_yr = current_year - 2
        else:
            start_yr = -1

        yr = start_yr
        while yr in annual_map:
            consec += 1
            yr -= 1

        # Completed years for CAGR (exclude potentially incomplete current year unless no earlier years)
        completed_years = sorted([y for y in annual_map if y < current_year])
        if not completed_years:
            completed_years = sorted(annual_map.keys())
        latest_annual_dps = annual_map[completed_years[-1]] if completed_years else None

        div_cagr_3y: float | None = None
        if len(completed_years) >= 4:
            y_end = completed_years[-1]
            y_start = y_end - 3
            if y_start in annual_map and annual_map[y_start] > 0:
                div_cagr_3y = ((annual_map[y_end] / annual_map[y_start]) ** (1.0 / 3.0) - 1.0) * 100.0

        div_cagr_5y: float | None = None
        if len(completed_years) >= 6:
            y_end = completed_years[-1]
            y_start = y_end - 5
            if y_start in annual_map and annual_map[y_start] > 0:
                div_cagr_5y = ((annual_map[y_end] / annual_map[y_start]) ** (1.0 / 5.0) - 1.0) * 100.0

        # TTM DPS calculation based on ex_date / pay_date / end_date in trailing 370 days
        cutoff_dt = datetime.now() - timedelta(days=370)
        ttm_dps = 0.0
        for _, row in df.iterrows():
            ref_str = (
                str(row.get("ex_date") or "").strip()
                or str(row.get("pay_date") or "").strip()
                or str(row.get("end_date") or "").strip()
            )
            dt_parsed = None
            for fmt in ("%Y-%m-%d", "%Y%m%d"):
                try:
                    dt_parsed = datetime.strptime(ref_str[:10], fmt)
                    break
                except ValueError:
                    continue
            if dt_parsed and dt_parsed >= cutoff_dt:
                ttm_dps += float(row["cash_div_pre_tax"])

        # Fallback if ex_date missing on recent records: use latest completed annual DPS
        if ttm_dps <= 0 and latest_annual_dps is not None:
            ttm_dps = latest_annual_dps

        calc_yield = (
            round((ttm_dps / close_price) * 100.0, 2)
            if (close_price and close_price > 0 and ttm_dps > 0)
            else None
        )
        # Prefer quote dv_ttm for CN (Tushare official) if available, else calculated yield
        if market == "CN":
            final_yield = dv_ttm_quote if dv_ttm_quote is not None else calc_yield
            if final_yield and close_price and ttm_dps <= 0:
                ttm_dps = close_price * final_yield / 100.0
        else:
            final_yield = calc_yield if calc_yield is not None else dv_ttm_quote

        return {
            "consecutive_div_years": consec,
            "div_cagr_3y": round(div_cagr_3y, 2) if div_cagr_3y is not None else None,
            "div_cagr_5y": round(div_cagr_5y, 2) if div_cagr_5y is not None else None,
            "ttm_dps": round(ttm_dps, 4),
            "dividend_yield_ttm": round(final_yield, 2) if final_yield is not None else None,
            "annual_div_map": annual_map,
            "latest_annual_dps": latest_annual_dps,
        }

    @staticmethod
    def _compute_financial_metrics(
        fin_df: pd.DataFrame,
        ttm_dps: float,
        latest_annual_dps: float | None,
        total_mv: float | None,
        close_price: float | None,
        market: str,
    ) -> dict[str, Any]:
        if fin_df.empty:
            return {
                "roe": None,
                "roe_3y_avg": None,
                "netprofit_yoy": None,
                "revenue_yoy": None,
                "debt_to_assets": None,
                "debt_to_equity": None,
                "eps": None,
                "free_cashflow": None,
                "operating_cashflow": None,
                "payout_ratio": None,
                "fcf_dividend_coverage": None,
            }

        df = fin_df.sort_values("report_period", ascending=False).reset_index(drop=True)
        latest = df.iloc[0]

        roe = to_float(latest.get("roe"))
        # For 3Y average ROE, prefer annual reports (ending in 1231) if available
        annual_rows = df[df["report_period"].astype(str).str.endswith("1231")]
        roe_source = annual_rows if not annual_rows.empty else df
        roe_vals = pd.to_numeric(roe_source["roe"], errors="coerce").dropna().head(3)
        roe_3y_avg = round(float(roe_vals.mean()), 2) if not roe_vals.empty else roe

        eps = to_float(latest.get("eps"))
        # If latest is interim (not 1231) and we have annual EPS, check if interim EPS is lower than annual
        annual_eps = (
            to_float(annual_rows.iloc[0].get("eps")) if not annual_rows.empty else None
        )
        ref_eps = annual_eps if (annual_eps and annual_eps > 0) else eps

        payout_ratio = to_float(latest.get("payout_ratio"))
        if payout_ratio is None and ref_eps and ref_eps > 0:
            ref_dps = latest_annual_dps if (latest_annual_dps and latest_annual_dps > 0) else ttm_dps
            if ref_dps and ref_dps > 0:
                payout_ratio = round((ref_dps / ref_eps) * 100.0, 2)

        fcf = to_float(latest.get("free_cashflow"))
        if fcf is None and not annual_rows.empty:
            fcf = to_float(annual_rows.iloc[0].get("free_cashflow"))
        ocf = to_float(latest.get("operating_cashflow"))
        ocfps = to_float(latest.get("ocfps"))

        fcf_coverage: float | None = None
        if fcf is not None and total_mv and close_price and close_price > 0 and ttm_dps > 0:
            total_shares = total_mv / close_price
            total_div_payout = total_shares * ttm_dps
            if total_div_payout > 0:
                fcf_coverage = round(fcf / total_div_payout, 2)
        elif ocfps is not None and ttm_dps > 0:
            fcf_coverage = round(ocfps / ttm_dps, 2)

        return {
            "roe": round(roe, 2) if roe is not None else None,
            "roe_3y_avg": roe_3y_avg,
            "netprofit_yoy": to_float(latest.get("netprofit_yoy")),
            "revenue_yoy": to_float(latest.get("revenue_yoy")),
            "debt_to_assets": to_float(latest.get("debt_to_assets")),
            "debt_to_equity": to_float(latest.get("debt_to_equity")),
            "eps": eps,
            "free_cashflow": fcf,
            "operating_cashflow": ocf,
            "payout_ratio": round(payout_ratio, 2) if payout_ratio is not None else None,
            "fcf_dividend_coverage": fcf_coverage,
        }

    @staticmethod
    def _compute_scores(
        row: dict[str, Any],
        market: str,
        weights: dict[str, float],
        is_financial: bool,
        is_etf: bool,
    ) -> dict[str, Any]:
        # 1. Dividend Yield (0-100)
        dy = row.get("dividend_yield_ttm")
        if dy is None:
            s_yield = 0.0
        elif dy <= 10.0:
            low_b = 2.0 if market == "CN" else 1.5
            high_b = 7.5 if market == "CN" else 6.0
            s_yield = _linear_scale(dy, low_b, high_b, default=0.0)
        else:
            # Penalize extreme yields > 10% slightly as potential yield trap
            s_yield = max(55.0, 100.0 - (dy - 10.0) * 6.0)

        # 2. Dividend Stability & Growth (0-100)
        consec = row.get("consecutive_div_years") or 0
        cagr = row.get("div_cagr_3y")
        s_consec = _linear_scale(consec, 1.0, 10.0 if market == "CN" else 20.0, default=10.0)
        s_cagr = _linear_scale(cagr, -5.0, 15.0, default=55.0)
        s_stability = round(0.70 * s_consec + 0.30 * s_cagr, 1)

        # 3. Profitability & Quality (0-100)
        if is_etf:
            s_quality = 75.0  # Diversified ETF neutral-positive quality score
        else:
            roe_ref = row.get("roe_3y_avg") if row.get("roe_3y_avg") is not None else row.get("roe")
            s_roe = _linear_scale(roe_ref, 4.0, 22.0, default=35.0)
            s_growth = _linear_scale(row.get("netprofit_yoy"), -15.0, 25.0, default=50.0)
            s_quality = round(0.75 * s_roe + 0.25 * s_growth, 1)

        # 4. Safety & Cashflow (0-100)
        if is_etf:
            s_safety = 80.0
        else:
            payout = row.get("payout_ratio")
            if payout is None:
                s_payout = 50.0
            elif 25.0 <= payout <= 65.0:
                s_payout = 95.0
            elif payout < 25.0:
                s_payout = _linear_scale(payout, 5.0, 25.0, default=45.0) * 0.85
            else:
                s_payout = _inverse_scale(payout, 65.0, 105.0, default=40.0)

            fcf_cov = row.get("fcf_dividend_coverage")
            if is_financial:
                s_fcf = 75.0  # Financial institutions judged by capital adequacy rather than industrial FCF
            else:
                s_fcf = _linear_scale(fcf_cov, 0.3, 2.5, default=45.0)
            s_safety = round(0.50 * s_payout + 0.50 * s_fcf, 1)

        # 5. Valuation & Low Volatility (0-100)
        s_pe = _inverse_scale(row.get("pe_ttm"), 5.0, 30.0 if market == "CN" else 35.0, default=50.0)
        s_pb = _inverse_scale(row.get("pb"), 0.5, 4.0 if market == "CN" else 8.0, default=50.0)
        s_vol = _inverse_scale(row.get("annual_volatility"), 12.0, 48.0, default=55.0)
        s_val_vol = round(0.35 * s_pe + 0.20 * s_pb + 0.45 * s_vol, 1)

        total_weight = sum(float(weights.get(k, 0.0)) for k in (
            "dividend_yield",
            "dividend_stability",
            "profitability_quality",
            "safety_cashflow",
            "valuation_low_vol",
        ))
        if total_weight <= 0:
            total_weight = 100.0

        total_score = (
            s_yield * float(weights.get("dividend_yield", 25.0))
            + s_stability * float(weights.get("dividend_stability", 20.0))
            + s_quality * float(weights.get("profitability_quality", 20.0))
            + s_safety * float(weights.get("safety_cashflow", 15.0))
            + s_val_vol * float(weights.get("valuation_low_vol", 20.0))
        ) / total_weight

        total_score = round(total_score, 1)
        if total_score >= 82:
            rating = "S"
        elif total_score >= 70:
            rating = "A"
        elif total_score >= 58:
            rating = "B"
        else:
            rating = "C"

        return {
            "score_yield": s_yield,
            "score_stability": s_stability,
            "score_quality": s_quality,
            "score_safety": s_safety,
            "score_val_vol": s_val_vol,
            "total_score": total_score,
            "rating": rating,
        }

    def screen(
        self,
        market: str,
        symbols: list[str],
        screener_config: dict[str, Any] | None = None,
        weights: dict[str, float] | None = None,
    ) -> ScreenerResult:
        """Screen and score candidate symbols strictly from SQLite cached data."""
        mkt = market.upper().strip()
        cfg = screener_config or config.DEFAULT_SCREENER_CONFIG[mkt]
        w = weights or config.DEFAULT_SCORE_WEIGHTS

        norm_syms = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
        if not norm_syms:
            empty = pd.DataFrame()
            return ScreenerResult(market=mkt, passed_df=empty, all_df=empty, summary={
                "total_scanned": 0, "passed_count": 0, "avg_yield": 0.0, "avg_score": 0.0
            })

        meta_df = self.dao.get_stocks_meta(mkt, norm_syms)
        quotes_df = self.dao.get_market_quotes(mkt, norm_syms)
        divs_df = self.dao.get_dividend_history(mkt, norm_syms)
        fins_df = self.dao.get_financials(mkt, norm_syms)

        meta_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in meta_df.iterrows()} if not meta_df.empty else {}
        quote_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in quotes_df.iterrows()} if not quotes_df.empty else {}
        div_groups = {k: g for k, g in divs_df.groupby("symbol")} if not divs_df.empty else {}
        fin_groups = {k: g for k, g in fins_df.groupby("symbol")} if not fins_df.empty else {}

        records: list[dict[str, Any]] = []
        for sym in norm_syms:
            meta = meta_map.get(sym, {})
            quote = quote_map.get(sym, {})
            div_g = div_groups.get(sym, pd.DataFrame())
            fin_g = fin_groups.get(sym, pd.DataFrame())

            name = str(meta.get("name") or sym)
            industry = str(meta.get("industry") or "")
            sector = str(meta.get("sector") or "")
            is_etf = bool(meta.get("is_etf"))
            close_price = to_float(quote.get("close_price"))
            pe_ttm = to_float(quote.get("pe_ttm"))
            pb = to_float(quote.get("pb"))
            dv_ttm_quote = to_float(quote.get("dv_ttm"))
            total_mv = to_float(quote.get("total_mv"))
            ann_vol = to_float(quote.get("annual_volatility"))
            trade_date = str(quote.get("trade_date") or "")

            div_m = self._compute_dividend_metrics(div_g, close_price, mkt, dv_ttm_quote)
            fin_m = self._compute_financial_metrics(
                fin_g,
                div_m["ttm_dps"],
                div_m["latest_annual_dps"],
                total_mv,
                close_price,
                mkt,
            )

            if mkt == "CN":
                is_financial = industry in config.CN_FINANCIAL_INDUSTRIES
                mv_display = round(total_mv / 1e8, 2) if total_mv is not None else None  # 亿元
            else:
                is_financial = sector in config.US_FINANCIAL_SECTORS
                mv_display = round(total_mv / 1e9, 2) if total_mv is not None else None  # Billion USD

            cn_name = config.US_TICKER_CN_NAMES.get(sym, "—") if mkt == "US" else name
            sector_cn = config.US_SECTOR_CN_NAMES.get(sector, sector) if mkt == "US" else sector

            row: dict[str, Any] = {
                "market": mkt,
                "symbol": sym,
                "name": name,
                "cn_name": cn_name,
                "industry": industry,
                "sector": sector,
                "sector_cn": sector_cn,
                "is_etf": is_etf,
                "is_financial": is_financial,
                "trade_date": trade_date,
                "close_price": close_price,
                "market_cap_display": mv_display,
                "pe_ttm": round(pe_ttm, 2) if pe_ttm is not None else None,
                "pb": round(pb, 2) if pb is not None else None,
                "annual_volatility": ann_vol,
                "dividend_yield_ttm": div_m["dividend_yield_ttm"],
                "ttm_dps": div_m["ttm_dps"],
                "consecutive_div_years": div_m["consecutive_div_years"],
                "div_cagr_3y": div_m["div_cagr_3y"],
                "div_cagr_5y": div_m["div_cagr_5y"],
                "roe": fin_m["roe"],
                "roe_3y_avg": fin_m["roe_3y_avg"],
                "payout_ratio": fin_m["payout_ratio"],
                "debt_to_assets": fin_m["debt_to_assets"],
                "debt_to_equity": fin_m["debt_to_equity"],
                "fcf_dividend_coverage": fin_m["fcf_dividend_coverage"],
                "free_cashflow": fin_m["free_cashflow"],
                "netprofit_yoy": fin_m["netprofit_yoy"],
                "revenue_yoy": fin_m["revenue_yoy"],
            }

            # Evaluate hard filter rules
            reject_reasons: list[str] = []
            warnings: list[str] = []

            if close_price is None or close_price <= 0:
                reject_reasons.append("缺少有效行情价格")

            if mkt == "CN":
                if cfg.get("exclude_st", True) and "ST" in name.upper():
                    reject_reasons.append("剔除ST/*ST风险股")
                wl = set(cfg.get("industry_whitelist") or [])
                bl = set(cfg.get("industry_blacklist") or [])
                if wl and industry not in wl:
                    reject_reasons.append(f"行业[{industry}]不在白名单")
                if industry in bl:
                    reject_reasons.append(f"行业[{industry}]在黑名单")

                min_mv = float(cfg.get("min_market_cap_yi", 100.0))
                if mv_display is None or mv_display < min_mv:
                    reject_reasons.append(f"市值<{min_mv:.0f}亿")
            else:
                wl = set(cfg.get("sector_whitelist") or [])
                bl = set(cfg.get("sector_blacklist") or [])
                if wl and sector not in wl:
                    reject_reasons.append(f"板块[{sector}]不在白名单")
                if sector in bl:
                    reject_reasons.append(f"板块[{sector}]在黑名单")

                min_mv = float(cfg.get("min_market_cap_billion", 5.0))
                if mv_display is None or mv_display < min_mv:
                    reject_reasons.append(f"市值/规模<{min_mv:.1f}B$")

            dy = row["dividend_yield_ttm"]
            min_dy = float(cfg.get("min_dividend_yield", 3.5))
            max_dy = float(cfg.get("max_dividend_yield", 15.0))
            if dy is None or dy < min_dy:
                reject_reasons.append(f"股息率<{min_dy:.1f}%")
            elif dy > max_dy:
                reject_reasons.append(f"股息率>{max_dy:.1f}%(疑似陷阱)")
            elif dy > 9.5:
                warnings.append("超高股息提示(>9.5%，需核查持续性)")

            min_years = int(cfg.get("min_consecutive_div_years", 3))
            if div_m["consecutive_div_years"] < min_years:
                reject_reasons.append(f"连续分红<{min_years}年")

            min_pe = float(cfg.get("min_pe_ttm", 1.0))
            max_pe = float(cfg.get("max_pe_ttm", 25.0))
            if pe_ttm is None or pe_ttm < min_pe or pe_ttm > max_pe:
                if not is_etf or pe_ttm is not None:
                    reject_reasons.append(f"PE不在[{min_pe:.0f}, {max_pe:.0f}]区间")

            max_pb = float(cfg.get("max_pb", 5.0))
            if pb is not None and pb > max_pb:
                reject_reasons.append(f"PB>{max_pb:.1f}")

            max_vol = float(cfg.get("max_volatility", 45.0))
            if ann_vol is not None and ann_vol > max_vol:
                reject_reasons.append(f"年化波动率>{max_vol:.0f}%")

            if not is_etf:
                roe_check = row["roe_3y_avg"] if row["roe_3y_avg"] is not None else row["roe"]
                min_roe = float(cfg.get("min_roe", 8.0))
                if roe_check is None or roe_check < min_roe:
                    reject_reasons.append(f"ROE<{min_roe:.1f}%")

                payout = row["payout_ratio"]
                min_po = float(cfg.get("min_payout_ratio", 10.0))
                max_po = float(cfg.get("max_payout_ratio", 85.0))
                if payout is not None:
                    if payout < min_po:
                        reject_reasons.append(f"派息率<{min_po:.0f}%偏抠门")
                    elif payout > max_po:
                        reject_reasons.append(f"派息率>{max_po:.0f}%不可持续")
                    elif payout > 80.0:
                        warnings.append("派息率偏高(>80%)")

                if not is_financial:
                    if mkt == "CN":
                        max_debt = float(cfg.get("max_debt_to_assets", 75.0))
                        if row["debt_to_assets"] is not None and row["debt_to_assets"] > max_debt:
                            reject_reasons.append(f"资产负债率>{max_debt:.0f}%")
                    else:
                        max_dte = float(cfg.get("max_debt_to_equity", 200.0))
                        if row["debt_to_equity"] is not None and row["debt_to_equity"] > max_dte:
                            reject_reasons.append(f"D/E>{max_dte:.0f}%")

                    if cfg.get("require_positive_fcf", True):
                        fcf_val = row["free_cashflow"]
                        fcf_cov = row["fcf_dividend_coverage"]
                        if fcf_val is not None and fcf_val <= 0:
                            reject_reasons.append("自由现金流为负")
                        elif fcf_cov is not None and fcf_cov < 0.7:
                            warnings.append("自由现金流对分红覆盖不足(<0.7x)")

                if row["netprofit_yoy"] is not None and row["netprofit_yoy"] < -25.0:
                    warnings.append(f"净利润大幅下滑({row['netprofit_yoy']:.1f}%)")

            scores = self._compute_scores(row, mkt, w, is_financial, is_etf)
            row.update(scores)
            row["passed"] = len(reject_reasons) == 0
            row["reject_reasons"] = "；".join(reject_reasons)
            row["warning_flags"] = "；".join(warnings)
            records.append(row)

        all_df = pd.DataFrame(records)
        if not all_df.empty:
            all_df = all_df.sort_values(
                by=["passed", "total_score", "dividend_yield_ttm"],
                ascending=[False, False, False],
                na_position="last",
            ).reset_index(drop=True)
            passed_df = all_df[all_df["passed"]].reset_index(drop=True)
        else:
            passed_df = all_df.copy()

        summary = {
            "total_scanned": len(all_df),
            "passed_count": len(passed_df),
            "avg_yield": round(float(passed_df["dividend_yield_ttm"].dropna().mean()), 2)
            if not passed_df.empty and not passed_df["dividend_yield_ttm"].dropna().empty
            else 0.0,
            "avg_score": round(float(passed_df["total_score"].dropna().mean()), 1)
            if not passed_df.empty
            else 0.0,
            "avg_volatility": round(float(passed_df["annual_volatility"].dropna().mean()), 2)
            if not passed_df.empty and not passed_df["annual_volatility"].dropna().empty
            else 0.0,
        }
        return ScreenerResult(market=mkt, passed_df=passed_df, all_df=all_df, summary=summary)

    def get_stock_detail(self, market: str, symbol: str) -> dict[str, Any]:
        """Return historical dividends and financials for a single stock inspector view."""
        mkt = market.upper().strip()
        sym = symbol.upper().strip()
        meta_df = self.dao.get_stocks_meta(mkt, [sym])
        quote_df = self.dao.get_market_quotes(mkt, [sym])
        div_df = self.dao.get_dividend_history(mkt, [sym])
        fin_df = self.dao.get_financials(mkt, [sym])

        annual_div_df = pd.DataFrame()
        if not div_df.empty:
            sub = div_df.copy()
            if mkt == "CN" and "div_proc" in sub.columns:
                impl = sub[sub["div_proc"].fillna("") == "实施"]
                if not impl.empty:
                    sub = impl
            sub["cash_div_pre_tax"] = pd.to_numeric(sub["cash_div_pre_tax"], errors="coerce").fillna(0.0)
            sub = sub[sub["cash_div_pre_tax"] > 0]
            if not sub.empty:
                annual_div_df = (
                    sub.groupby("fiscal_year", as_index=False)["cash_div_pre_tax"]
                    .sum()
                    .sort_values("fiscal_year", ascending=True)
                )

        return {
            "meta": meta_df.iloc[0].to_dict() if not meta_df.empty else {},
            "quote": quote_df.iloc[0].to_dict() if not quote_df.empty else {},
            "dividends_raw": div_df,
            "dividends_annual": annual_div_df,
            "financials": fin_df,
        }
