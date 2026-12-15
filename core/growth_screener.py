"""US Quality Growth & Core ETF dual-track screening and comparison engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

import config
from db.dao import MarketDataDAO, to_float


@dataclass
class GrowthScreenerResult:
    """Output of Track A: US Quality Moat & Growth Stock Screener."""

    passed_df: pd.DataFrame
    all_df: pd.DataFrame
    summary: dict[str, Any]


@dataclass
class ETFComparisonResult:
    """Output of Track B: US Core & Growth ETF Horizontal Comparison Pool."""

    df: pd.DataFrame
    summary: dict[str, Any]


def _clip_score(val: float) -> float:
    return round(float(min(100.0, max(0.0, val))), 1)


def _linear_scale_or_none(val: float | None, low: float, high: float) -> float | None:
    if val is None or np.isnan(val):
        return None
    if high == low:
        return 50.0
    return _clip_score(((float(val) - low) / (high - low)) * 100.0)


def _inverse_scale_or_none(
    val: float | None, best_low: float, worst_high: float
) -> float | None:
    if val is None or np.isnan(val):
        return None
    if worst_high == best_low:
        return 50.0
    return _clip_score(((worst_high - float(val)) / (worst_high - best_low)) * 100.0)


class USGrowthScreener:
    """Dual-track US Quality Growth screener (Moat Stocks + Core ETFs)."""

    def __init__(self, dao: MarketDataDAO) -> None:
        self.dao = dao

    @staticmethod
    def _compute_normalized_quality_score(
        row: dict[str, Any], is_financial_exempt: bool
    ) -> dict[str, Any]:
        """Compute 100-point quality score, normalizing weights across non-null sub-scores."""
        # 1. Moat / Capital Return (weight 25)
        cap_ret = row.get("roic") if row.get("roic") is not None else row.get("roe")
        s_moat = _linear_scale_or_none(
            cap_ret, 6.0 if is_financial_exempt else 10.0, 30.0
        )

        # 2. Endogenous Growth (weight 25): max/avg of rev_cagr & fcf_cagr
        g_vals = [
            v for v in (row.get("revenue_cagr"), row.get("fcf_cagr")) if v is not None
        ]
        best_g = sum(g_vals) / len(g_vals) if g_vals else None
        s_growth = _linear_scale_or_none(best_g, 0.0, 22.0)

        # 3. Shareholder Yield (weight 15): dv_ttm + buyback_yield
        s_yield = _linear_scale_or_none(row.get("shareholder_yield"), 0.0, 5.5)

        # 4. Valuation Safety Margin (weight 20)
        pe = row.get("pe_ttm")
        peg = row.get("peg_ratio")
        pb = row.get("pb")
        if is_financial_exempt:
            val_parts = [
                x
                for x in (
                    _inverse_scale_or_none(pb, 0.8, 2.5),
                    _inverse_scale_or_none(pe, 8.0, 30.0),
                )
                if x is not None
            ]
        else:
            val_parts = [
                x
                for x in (
                    _inverse_scale_or_none(pe, 12.0, 48.0),
                    _inverse_scale_or_none(peg if (peg and peg > 0) else None, 0.7, 2.8),
                )
                if x is not None
            ]
        s_val = round(sum(val_parts) / len(val_parts), 1) if val_parts else None

        # 5. Defense (weight 15): volatility + max drawdown
        mdd_ref = (
            row.get("max_drawdown_3y")
            if row.get("max_drawdown_3y") is not None
            else row.get("max_drawdown_1y")
        )
        def_parts = [
            x
            for x in (
                _inverse_scale_or_none(row.get("annual_volatility"), 15.0, 48.0),
                _inverse_scale_or_none(mdd_ref, 12.0, 50.0),
            )
            if x is not None
        ]
        s_def = round(sum(def_parts) / len(def_parts), 1) if def_parts else None

        weighted_dims = [
            (s_moat, 25.0),
            (s_growth, 25.0),
            (s_yield, 15.0),
            (s_val, 20.0),
            (s_def, 15.0),
        ]
        valid_pairs = [(sc, wt) for sc, wt in weighted_dims if sc is not None]
        if valid_pairs:
            total_wt = sum(wt for _, wt in valid_pairs)
            total_score = round(sum(sc * wt for sc, wt in valid_pairs) / total_wt, 1)
        else:
            total_score = 0.0

        if total_score >= 82:
            rating = "S"
        elif total_score >= 70:
            rating = "A"
        elif total_score >= 58:
            rating = "B"
        else:
            rating = "C"

        return {
            "score_moat": s_moat,
            "score_growth": s_growth,
            "score_shareholder_yield": s_yield,
            "score_valuation": s_val,
            "score_defense": s_def,
            "total_score": total_score,
            "rating": rating,
        }

    def screen_quality_growth(
        self,
        symbols: list[str],
        growth_config: dict[str, Any] | None = None,
    ) -> GrowthScreenerResult:
        """Track A: Screen & score US moat/growth stocks strictly from SQLite cache."""
        cfg = growth_config or config.DEFAULT_US_GROWTH_CONFIG
        norm_syms = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
        if not norm_syms:
            empty = pd.DataFrame()
            return GrowthScreenerResult(
                passed_df=empty,
                all_df=empty,
                summary={"total_scanned": 0, "passed_count": 0, "avg_roe": 0.0, "avg_score": 0.0},
            )

        meta_df = self.dao.get_stocks_meta("US", norm_syms)
        quotes_df = self.dao.get_market_quotes("US", norm_syms)
        fins_df = self.dao.get_financials("US", norm_syms)

        meta_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in meta_df.iterrows()} if not meta_df.empty else {}
        quote_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in quotes_df.iterrows()} if not quotes_df.empty else {}
        fin_map: dict[str, dict[str, Any]] = {}
        if not fins_df.empty:
            for _, r in fins_df.sort_values("report_period", ascending=False).iterrows():
                s_u = str(r["symbol"]).upper()
                if s_u not in fin_map:
                    fin_map[s_u] = r.to_dict()

        records: list[dict[str, Any]] = []
        for sym in norm_syms:
            meta = meta_map.get(sym, {})
            quote = quote_map.get(sym, {})
            fin = fin_map.get(sym, {})

            name = str(meta.get("name") or sym)
            cn_name = config.US_TICKER_CN_NAMES.get(sym, "—")
            sector = str(meta.get("sector") or "")
            sector_cn = config.US_SECTOR_CN_NAMES.get(sector, sector)

            close_price = to_float(quote.get("close_price"))
            pe_ttm = to_float(quote.get("pe_ttm"))
            pb = to_float(quote.get("pb"))
            peg = to_float(quote.get("peg_ratio"))
            dv_ttm = to_float(quote.get("dv_ttm"), 0.0) or 0.0
            total_mv = to_float(quote.get("total_mv"))
            mv_b = round(total_mv / 1e9, 2) if total_mv is not None else None
            ann_vol = to_float(quote.get("annual_volatility"))
            mdd_1y = to_float(quote.get("max_drawdown_1y"))
            mdd_3y = to_float(quote.get("max_drawdown_3y"))

            roe = to_float(fin.get("roe"))
            roic = to_float(fin.get("roic"))
            rev_cagr = to_float(fin.get("revenue_cagr"))
            if rev_cagr is None:
                rev_cagr = to_float(fin.get("revenue_yoy"))
            fcf_cagr = to_float(fin.get("fcf_cagr"))
            dte = to_float(fin.get("debt_to_equity"))
            fcf = to_float(fin.get("free_cashflow"))
            buyback_y = to_float(fin.get("buyback_yield"), 0.0) or 0.0
            sh_yield = to_float(fin.get("shareholder_yield"))
            if sh_yield is None:
                sh_yield = round(dv_ttm + buyback_y, 2)

            is_fin_giant = bool(cfg.get("financial_giant_exemption", True)) and (
                sector in config.US_FINANCIAL_SECTORS or sym in ("BRK-B", "BRK-A")
            )

            reject_reasons: list[str] = []
            warnings: list[str] = []

            if close_price is None or close_price <= 0:
                reject_reasons.append("缺少有效行情价格")

            min_mv_b = float(cfg.get("min_market_cap_billion", 20.0))
            if mv_b is None or mv_b < min_mv_b:
                reject_reasons.append(f"市值<{min_mv_b:.0f}B$")

            if is_fin_giant:
                # Special exemption for Berkshire & financial giants
                fin_pb_max = float(cfg.get("financial_max_pb", 1.8))
                fin_roe_min = float(cfg.get("financial_min_roe", 10.0))
                pb_ok = pb is not None and 0 < pb <= fin_pb_max
                roe_ok = roe is not None and roe >= fin_roe_min
                if not (pb_ok or roe_ok):
                    reject_reasons.append(
                        f"金融特判未满足(PB≤{fin_pb_max:.1f} 或 ROE≥{fin_roe_min:.0f}%)"
                    )
                else:
                    warnings.append("已触发金融/控股巨头估值与D/E豁免")
            else:
                min_roe = float(cfg.get("min_roe", 15.0))
                cap_ret = roic if roic is not None else roe
                if cap_ret is None or cap_ret < min_roe:
                    reject_reasons.append(f"ROE/ROIC<{min_roe:.1f}%")

                min_g = float(cfg.get("min_growth_cagr", 8.0))
                g_candidates = [v for v in (rev_cagr, fcf_cagr) if v is not None]
                if not g_candidates:
                    warnings.append("缺失多年营收/FCF增速")
                elif max(g_candidates) < min_g:
                    reject_reasons.append(f"营收/FCF增速<{min_g:.1f}%")

                # Valuation PE / PEG check
                max_pe = float(cfg.get("max_pe_ttm", 35.0))
                max_peg = float(cfg.get("max_peg", 2.0))
                v_mode = str(cfg.get("valuation_mode", "pe_or_peg"))
                pe_pass = pe_ttm is not None and 0 < pe_ttm <= max_pe
                peg_pass = peg is not None and 0 < peg <= max_peg

                if v_mode == "pe_only":
                    if not pe_pass:
                        reject_reasons.append(f"PE>{max_pe:.0f}或缺失")
                elif v_mode == "peg_only":
                    if peg is None:
                        warnings.append("PEG缺失，跳过PEG检查")
                    elif not peg_pass:
                        reject_reasons.append(f"PEG>{max_peg:.1f}")
                elif v_mode == "both":
                    if not pe_pass:
                        reject_reasons.append(f"PE>{max_pe:.0f}")
                    if peg is not None and not peg_pass:
                        reject_reasons.append(f"PEG>{max_peg:.1f}")
                else:  # pe_or_peg
                    if peg is None:
                        if not pe_pass:
                            reject_reasons.append(f"PE>{max_pe:.0f}(且PEG缺失)")
                    elif not (pe_pass or peg_pass):
                        reject_reasons.append(f"PE>{max_pe:.0f}且PEG>{max_peg:.1f}")

                max_dte = float(cfg.get("max_debt_to_equity", 150.0))
                if dte is not None and dte > max_dte:
                    reject_reasons.append(f"D/E>{max_dte:.0f}%")

                if cfg.get("require_positive_fcf", True) and fcf is not None and fcf <= 0:
                    reject_reasons.append("自由现金流为负")

            max_vol = float(cfg.get("max_volatility", 40.0))
            if ann_vol is not None and ann_vol > max_vol:
                reject_reasons.append(f"波动率>{max_vol:.0f}%")

            max_mdd_limit = float(cfg.get("max_drawdown", 35.0))
            mdd_check = mdd_1y if mdd_1y is not None else mdd_3y
            if mdd_check is not None and mdd_check > max_mdd_limit:
                reject_reasons.append(f"最大回撤>{max_mdd_limit:.0f}%")

            if peg is None:
                warnings.append("PEG缺失(已按有效维度归一化打分)")

            row: dict[str, Any] = {
                "symbol": sym,
                "cn_name": cn_name,
                "name": name,
                "sector": sector,
                "sector_cn": sector_cn,
                "close_price": close_price,
                "market_cap_b": mv_b,
                "roic": round(roic, 2) if roic is not None else None,
                "roe": round(roe, 2) if roe is not None else None,
                "revenue_cagr": round(rev_cagr, 2) if rev_cagr is not None else None,
                "fcf_cagr": round(fcf_cagr, 2) if fcf_cagr is not None else None,
                "dividend_yield_ttm": round(dv_ttm, 2),
                "buyback_yield": round(buyback_y, 2),
                "shareholder_yield": round(sh_yield, 2),
                "pe_ttm": round(pe_ttm, 2) if pe_ttm is not None else None,
                "peg_ratio": round(peg, 2) if peg is not None else None,
                "pb": round(pb, 2) if pb is not None else None,
                "debt_to_equity": round(dte, 1) if dte is not None else None,
                "max_drawdown_1y": mdd_1y,
                "max_drawdown_3y": mdd_3y,
                "annual_volatility": ann_vol,
                "is_financial_exempt": is_fin_giant,
            }
            scores = self._compute_normalized_quality_score(row, is_fin_giant)
            row.update(scores)
            row["passed"] = len(reject_reasons) == 0
            row["reject_reasons"] = "；".join(reject_reasons)
            row["warning_flags"] = "；".join(warnings)
            records.append(row)

        all_df = pd.DataFrame(records)
        if not all_df.empty:
            all_df = all_df.sort_values(
                by=["passed", "total_score", "shareholder_yield"],
                ascending=[False, False, False],
                na_position="last",
            ).reset_index(drop=True)
            passed_df = all_df[all_df["passed"]].reset_index(drop=True)
        else:
            passed_df = all_df.copy()

        summary = {
            "total_scanned": len(all_df),
            "passed_count": len(passed_df),
            "avg_roe": round(float(passed_df["roe"].dropna().mean()), 1)
            if not passed_df.empty and not passed_df["roe"].dropna().empty
            else 0.0,
            "avg_score": round(float(passed_df["total_score"].dropna().mean()), 1)
            if not passed_df.empty
            else 0.0,
            "avg_shareholder_yield": round(float(passed_df["shareholder_yield"].dropna().mean()), 2)
            if not passed_df.empty
            else 0.0,
        }
        return GrowthScreenerResult(passed_df=passed_df, all_df=all_df, summary=summary)

    def compare_core_etfs(self, symbols: list[str]) -> ETFComparisonResult:
        """Track B: Horizontal comparison of US core & growth ETFs (zero hard rejections)."""
        norm_syms = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
        if not norm_syms:
            empty = pd.DataFrame()
            return ETFComparisonResult(df=empty, summary={"count": 0, "avg_3y_cagr": 0.0, "avg_sharpe": 0.0})

        meta_df = self.dao.get_stocks_meta("US", norm_syms)
        quotes_df = self.dao.get_market_quotes("US", norm_syms)
        meta_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in meta_df.iterrows()} if not meta_df.empty else {}
        quote_map = {str(r["symbol"]).upper(): r.to_dict() for _, r in quotes_df.iterrows()} if not quotes_df.empty else {}

        rows: list[dict[str, Any]] = []
        for sym in norm_syms:
            meta = meta_map.get(sym, {})
            quote = quote_map.get(sym, {})
            if not quote and not meta:
                continue
            pct_3y = to_float(quote.get("price_percentile_3y"))
            if pct_3y is None:
                zone = "N/A"
            elif pct_3y <= 30.0:
                zone = "低位区间 (≤30%)"
            elif pct_3y >= 75.0:
                zone = "高位区间 (≥75%)"
            else:
                zone = "中性区间"

            rows.append(
                {
                    "symbol": sym,
                    "cn_name": config.US_TICKER_CN_NAMES.get(sym, "—"),
                    "name": str(meta.get("name") or sym),
                    "close_price": to_float(quote.get("close_price")),
                    "expense_ratio": to_float(quote.get("expense_ratio")),
                    "dividend_yield_ttm": to_float(quote.get("dv_ttm")),
                    "return_1y_cagr": to_float(quote.get("return_1y_cagr")),
                    "return_3y_cagr": to_float(quote.get("return_3y_cagr")),
                    "return_5y_cagr": to_float(quote.get("return_5y_cagr")),
                    "sharpe_ratio_3y": to_float(quote.get("sharpe_ratio_3y")),
                    "max_drawdown_3y": to_float(quote.get("max_drawdown_3y")),
                    "pe_ttm": to_float(quote.get("pe_ttm")),
                    "price_percentile_3y": pct_3y,
                    "valuation_zone": zone,
                }
            )

        df = pd.DataFrame(rows)
        if not df.empty:
            df = df.sort_values(
                by=["return_3y_cagr", "sharpe_ratio_3y"],
                ascending=[False, False],
                na_position="last",
            ).reset_index(drop=True)

        summary = {
            "count": len(df),
            "avg_3y_cagr": round(float(df["return_3y_cagr"].dropna().mean()), 2)
            if not df.empty and not df["return_3y_cagr"].dropna().empty
            else 0.0,
            "avg_sharpe": round(float(df["sharpe_ratio_3y"].dropna().mean()), 2)
            if not df.empty and not df["sharpe_ratio_3y"].dropna().empty
            else 0.0,
        }
        return ETFComparisonResult(df=df, summary=summary)
