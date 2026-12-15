"""Multi-currency portfolio analytics, YoC, Financial Freedom simulator, and 12-month calendar."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pandas as pd

import config
from core.tax_engine import TaxEngine
from data_providers.fx_client import FXClient
from db.dao import MarketDataDAO, PortfolioDAO, SettingsDAO, to_float


MONTH_LABELS = [f"{m}月" for m in range(1, 13)]


@dataclass
class PortfolioSummary:
    """Aggregated multi-currency portfolio & financial freedom KPIs."""

    holdings_count: int
    fx_rate_usd_cny: float
    total_cost_cny: float
    total_market_value_cny: float
    total_market_value_usd: float
    unrealized_pnl_cny: float
    unrealized_pnl_pct: float
    annual_gross_div_cny: float
    annual_net_div_cny: float
    monthly_net_div_cny: float
    weighted_current_yield_net_pct: float
    weighted_yoc_net_pct: float
    annual_expense_cny: float
    monthly_expense_cny: float
    freedom_ratio_pct: float
    monthly_gap_cny: float
    required_capital_cny: float
    additional_capital_needed_cny: float
    cn_value_cny: float
    us_value_cny: float
    cn_net_div_cny: float
    us_net_div_cny: float
    # Three-pillar 80/10/10 & dual-metric freedom fields
    cn_dividend_value_cny: float = 0.0
    us_dividend_value_cny: float = 0.0
    us_growth_value_cny: float = 0.0
    growth_swr_rate: float = 0.04
    growth_swr_annual_cny: float = 0.0
    combined_annual_passive_cny: float = 0.0
    combined_monthly_passive_cny: float = 0.0
    combined_freedom_ratio_pct: float = 0.0
    rebalance_threshold_pct: float = 3.0
    pillar_allocation: list[dict[str, Any]] = field(default_factory=list)
    rebalance_alerts: list[str] = field(default_factory=list)


@dataclass
class DividendCalendarData:
    """Projected 12-month cashflow breakdown and historical/upcoming events."""

    monthly_totals_df: pd.DataFrame
    holding_monthly_matrix_df: pd.DataFrame
    events_df: pd.DataFrame
    peak_month: str
    peak_amount_cny: float
    trough_month: str
    trough_amount_cny: float
    covered_months_count: int


class PortfolioAnalytics:
    """Computes cross-market dividend cashflows, YoC, tax tiers, and financial freedom metrics."""

    def __init__(
        self,
        market_dao: MarketDataDAO,
        portfolio_dao: PortfolioDAO,
        settings_dao: SettingsDAO,
        tax_engine: TaxEngine | None = None,
        fx_client: FXClient | None = None,
    ) -> None:
        self.market_dao = market_dao
        self.portfolio_dao = portfolio_dao
        self.settings_dao = settings_dao
        self.tax_engine = tax_engine or TaxEngine()
        self.fx_client = fx_client or FXClient(market_dao)

    def _compute_ttm_dps_for_symbol(
        self,
        market: str,
        symbol: str,
        div_df: pd.DataFrame,
        close_price: float | None,
        dv_ttm_quote: float | None,
    ) -> float:
        sub = div_df[div_df["symbol"] == symbol] if not div_df.empty else pd.DataFrame()
        if not sub.empty:
            if market == "CN" and "div_proc" in sub.columns:
                impl = sub[sub["div_proc"].fillna("") == "实施"]
                if not impl.empty:
                    sub = impl
            sub = sub.copy()
            sub["cash_div_pre_tax"] = pd.to_numeric(sub["cash_div_pre_tax"], errors="coerce").fillna(0.0)
            sub = sub[sub["cash_div_pre_tax"] > 0]
            if not sub.empty:
                # Prefer trailing 370 days by ex_date / pay_date / end_date
                cutoff = pd.Timestamp.now() - pd.Timedelta(days=370)
                ttm_sum = 0.0
                for _, r in sub.iterrows():
                    dt_str = (
                        str(r.get("ex_date") or "").strip()
                        or str(r.get("pay_date") or "").strip()
                        or str(r.get("end_date") or "").strip()
                    )
                    parsed = pd.to_datetime(dt_str[:10], errors="coerce")
                    if pd.notna(parsed) and parsed >= cutoff:
                        ttm_sum += float(r["cash_div_pre_tax"])
                if ttm_sum > 0:
                    return ttm_sum

                # Fallback to latest completed fiscal_year sum
                cur_yr = datetime.now().year
                sub["yr"] = pd.to_numeric(sub["fiscal_year"], errors="coerce")
                completed = sub[sub["yr"] < cur_yr]
                target = completed if not completed.empty else sub
                latest_yr = target["yr"].max()
                if pd.notna(latest_yr):
                    yr_sum = float(target[target["yr"] == latest_yr]["cash_div_pre_tax"].sum())
                    if yr_sum > 0:
                        return yr_sum

        if close_price and close_price > 0 and dv_ttm_quote and dv_ttm_quote > 0:
            return close_price * dv_ttm_quote / 100.0
        return 0.0

    def analyze_portfolio(
        self,
        freedom_settings: dict[str, Any] | None = None,
        fx_rate_override: float | None = None,
    ) -> tuple[pd.DataFrame, PortfolioSummary]:
        """Enrich all holdings with live quotes, tax tiers, YoC, and freedom metrics."""
        settings = freedom_settings or self.settings_dao.get_freedom_settings()
        annual_expense = max(1.0, float(settings.get("annual_expense_cny", 120000.0)))
        default_us_tax = float(settings.get("us_withholding_tax_rate", 0.10))
        growth_swr_rate = max(0.0, float(settings.get("growth_swr_rate", 0.04)))
        rebal_thresh = max(0.5, float(settings.get("rebalance_threshold_pct", 3.0)))
        targets = {
            "CN_DIVIDEND": float(settings.get("target_alloc_cn_dividend", 80.0)),
            "US_DIVIDEND": float(settings.get("target_alloc_us_dividend", 10.0)),
            "US_GROWTH": float(settings.get("target_alloc_us_growth", 10.0)),
        }

        if fx_rate_override and fx_rate_override > 0:
            fx_rate = float(fx_rate_override)
        else:
            fx_info = self.fx_client.get_usd_cny_rate(force_refresh=False)
            fx_rate = float(fx_info["rate"])

        holdings = self.portfolio_dao.list_holdings()
        if not holdings:
            empty_df = pd.DataFrame()
            empty_pillars = [
                {
                    "category": cat,
                    "label": config.ASSET_CATEGORY_LABELS[cat],
                    "actual_value_cny": 0.0,
                    "actual_pct": 0.0,
                    "target_pct": targets[cat],
                    "diff_pct": -targets[cat],
                    "status": "待建仓",
                    "rebalance_cny": 0.0,
                }
                for cat in ("CN_DIVIDEND", "US_DIVIDEND", "US_GROWTH")
            ]
            summary = PortfolioSummary(
                holdings_count=0,
                fx_rate_usd_cny=fx_rate,
                total_cost_cny=0.0,
                total_market_value_cny=0.0,
                total_market_value_usd=0.0,
                unrealized_pnl_cny=0.0,
                unrealized_pnl_pct=0.0,
                annual_gross_div_cny=0.0,
                annual_net_div_cny=0.0,
                monthly_net_div_cny=0.0,
                weighted_current_yield_net_pct=0.0,
                weighted_yoc_net_pct=0.0,
                annual_expense_cny=annual_expense,
                monthly_expense_cny=annual_expense / 12.0,
                freedom_ratio_pct=0.0,
                monthly_gap_cny=annual_expense / 12.0,
                required_capital_cny=0.0,
                additional_capital_needed_cny=0.0,
                cn_value_cny=0.0,
                us_value_cny=0.0,
                cn_net_div_cny=0.0,
                us_net_div_cny=0.0,
                growth_swr_rate=growth_swr_rate,
                rebalance_threshold_pct=rebal_thresh,
                pillar_allocation=empty_pillars,
            )
            return empty_df, summary

        cn_syms = [h["symbol"] for h in holdings if h["market"] == "CN"]
        us_syms = [h["symbol"] for h in holdings if h["market"] == "US"]

        meta_cn = self.market_dao.get_stocks_meta("CN", cn_syms) if cn_syms else pd.DataFrame()
        meta_us = self.market_dao.get_stocks_meta("US", us_syms) if us_syms else pd.DataFrame()
        quote_cn = self.market_dao.get_market_quotes("CN", cn_syms) if cn_syms else pd.DataFrame()
        quote_us = self.market_dao.get_market_quotes("US", us_syms) if us_syms else pd.DataFrame()
        div_cn = self.market_dao.get_dividend_history("CN", cn_syms) if cn_syms else pd.DataFrame()
        div_us = self.market_dao.get_dividend_history("US", us_syms) if us_syms else pd.DataFrame()

        meta_lookup: dict[tuple[str, str], dict[str, Any]] = {}
        for mkt, df in (("CN", meta_cn), ("US", meta_us)):
            if not df.empty:
                for _, r in df.iterrows():
                    meta_lookup[(mkt, str(r["symbol"]).upper())] = r.to_dict()

        quote_lookup: dict[tuple[str, str], dict[str, Any]] = {}
        for mkt, df in (("CN", quote_cn), ("US", quote_us)):
            if not df.empty:
                for _, r in df.iterrows():
                    quote_lookup[(mkt, str(r["symbol"]).upper())] = r.to_dict()

        enriched_rows: list[dict[str, Any]] = []
        for h in holdings:
            mkt = h["market"].upper()
            sym = h["symbol"].upper()
            shares = float(h["shares"])
            avg_cost = float(h["avg_cost"])
            buy_date = str(h["buy_date"])
            ccy = "CNY" if mkt == "CN" else "USD"
            ccy_to_cny = 1.0 if mkt == "CN" else fx_rate

            meta = meta_lookup.get((mkt, sym), {})
            quote = quote_lookup.get((mkt, sym), {})

            name = h.get("name") or meta.get("name") or sym
            industry = meta.get("industry") or meta.get("sector") or ("美股" if mkt == "US" else "A股")
            current_price = to_float(quote.get("close_price")) or avg_cost
            dv_ttm_quote = to_float(quote.get("dv_ttm"))

            div_df = div_cn if mkt == "CN" else div_us
            ttm_dps = self._compute_ttm_dps_for_symbol(mkt, sym, div_df, current_price, dv_ttm_quote)

            cost_native = shares * avg_cost
            mv_native = shares * current_price
            pnl_native = mv_native - cost_native
            pnl_pct = (pnl_native / cost_native * 100.0) if cost_native > 0 else 0.0

            holding_days = self.tax_engine.holding_days_from_buy_date(buy_date)
            gross_div_native = shares * ttm_dps
            tax_res = self.tax_engine.calculate(
                market=mkt,
                gross_amount=gross_div_native,
                holding_days=holding_days,
                default_us_rate=default_us_tax,
                override_rate=to_float(h.get("us_tax_rate_override")),
            )

            current_yield_gross = (ttm_dps / current_price * 100.0) if current_price > 0 else 0.0
            current_yield_net = current_yield_gross * (1.0 - tax_res.tax_rate)
            yoc_gross = (ttm_dps / avg_cost * 100.0) if avg_cost > 0 else 0.0
            yoc_net = yoc_gross * (1.0 - tax_res.tax_rate)

            enriched_rows.append(
                {
                    "id": h["id"],
                    "market": mkt,
                    "symbol": sym,
                    "name": name,
                    "industry": industry,
                    "asset_category": (h.get("asset_category") or "").strip()
                    or config.infer_default_asset_category(mkt, sym),
                    "asset_category_label": config.ASSET_CATEGORY_LABELS.get(
                        (h.get("asset_category") or "").strip()
                        or config.infer_default_asset_category(mkt, sym),
                        "美股-股息贵族",
                    ),
                    "currency": ccy,
                    "shares": shares,
                    "avg_cost": avg_cost,
                    "current_price": round(current_price, 3),
                    "buy_date": buy_date,
                    "holding_days": holding_days,
                    "account_name": h.get("account_name") or "",
                    "notes": h.get("notes") or "",
                    "us_tax_rate_override": to_float(h.get("us_tax_rate_override")),
                    "cost_native": round(cost_native, 2),
                    "market_value_native": round(mv_native, 2),
                    "cost_cny": round(cost_native * ccy_to_cny, 2),
                    "market_value_cny": round(mv_native * ccy_to_cny, 2),
                    "pnl_cny": round(pnl_native * ccy_to_cny, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "ttm_dps": round(ttm_dps, 4),
                    "annual_gross_div_native": round(gross_div_native, 2),
                    "annual_net_div_native": round(tax_res.net_amount, 2),
                    "annual_gross_div_cny": round(gross_div_native * ccy_to_cny, 2),
                    "annual_net_div_cny": round(tax_res.net_amount * ccy_to_cny, 2),
                    "tax_rate_pct": round(tax_res.tax_rate * 100.0, 1),
                    "tax_tier_label": tax_res.tax_tier_label,
                    "days_to_next_tier": tax_res.days_to_next_tier,
                    "current_yield_gross_pct": round(current_yield_gross, 2),
                    "current_yield_net_pct": round(current_yield_net, 2),
                    "yoc_gross_pct": round(yoc_gross, 2),
                    "yoc_net_pct": round(yoc_net, 2),
                }
            )

        df = pd.DataFrame(enriched_rows)
        total_cost_cny = float(df["cost_cny"].sum())
        total_mv_cny = float(df["market_value_cny"].sum())
        total_mv_usd = total_mv_cny / fx_rate if fx_rate > 0 else 0.0
        pnl_cny = total_mv_cny - total_cost_cny
        pnl_pct = (pnl_cny / total_cost_cny * 100.0) if total_cost_cny > 0 else 0.0

        annual_gross_cny = float(df["annual_gross_div_cny"].sum())
        annual_net_cny = float(df["annual_net_div_cny"].sum())
        monthly_net_cny = annual_net_cny / 12.0

        weighted_cy_net = (annual_net_cny / total_mv_cny * 100.0) if total_mv_cny > 0 else 0.0
        weighted_yoc_net = (annual_net_cny / total_cost_cny * 100.0) if total_cost_cny > 0 else 0.0

        freedom_ratio = (annual_net_cny / annual_expense) * 100.0
        monthly_expense = annual_expense / 12.0
        monthly_gap = max(0.0, monthly_expense - monthly_net_cny)

        eff_yield = weighted_cy_net / 100.0 if weighted_cy_net > 0 else 0.04
        required_capital = annual_expense / eff_yield
        additional_needed = max(0.0, required_capital - total_mv_cny)

        cn_sub = df[df["market"] == "CN"]
        us_sub = df[df["market"] == "US"]

        cn_div_val = float(df[df["asset_category"] == "CN_DIVIDEND"]["market_value_cny"].sum())
        us_div_val = float(df[df["asset_category"] == "US_DIVIDEND"]["market_value_cny"].sum())
        us_gro_val = float(df[df["asset_category"] == "US_GROWTH"]["market_value_cny"].sum())

        pillar_values = {
            "CN_DIVIDEND": cn_div_val,
            "US_DIVIDEND": us_div_val,
            "US_GROWTH": us_gro_val,
        }
        pillar_allocation: list[dict[str, Any]] = []
        rebalance_alerts: list[str] = []
        underweight_candidates: list[tuple[float, str, float]] = []

        for cat in ("CN_DIVIDEND", "US_DIVIDEND", "US_GROWTH"):
            val = pillar_values[cat]
            actual_pct = (val / total_mv_cny * 100.0) if total_mv_cny > 0 else 0.0
            target_pct = targets[cat]
            diff_pct = actual_pct - target_pct
            rebal_cny = (target_pct / 100.0) * total_mv_cny - val
            if diff_pct > rebal_thresh:
                status = f"超配 (+{diff_pct:.1f}%)"
            elif diff_pct < -rebal_thresh:
                status = f"低配 ({diff_pct:.1f}%)"
                underweight_candidates.append((diff_pct, config.ASSET_CATEGORY_LABELS[cat], rebal_cny))
            else:
                status = "均衡达标"

            pillar_allocation.append(
                {
                    "category": cat,
                    "label": config.ASSET_CATEGORY_LABELS[cat],
                    "actual_value_cny": round(val, 2),
                    "actual_pct": round(actual_pct, 2),
                    "target_pct": round(target_pct, 2),
                    "diff_pct": round(diff_pct, 2),
                    "status": status,
                    "rebalance_cny": round(rebal_cny, 2),
                }
            )

        if underweight_candidates:
            underweight_candidates.sort(key=lambda x: x[0])  # Most underweight first
            top_diff, top_label, top_need = underweight_candidates[0]
            rebalance_alerts.append(
                f"当前「{top_label}」低于目标配比 {abs(top_diff):.1f}%（偏离超 ±{rebal_thresh:.1f}% 阈值），"
                f"建议下一笔新增定投优先补买「{top_label}」（目标差额约 ¥{max(0.0, top_need):,.0f}）。"
            )
        for p in pillar_allocation:
            if p["diff_pct"] > rebal_thresh:
                rebalance_alerts.append(
                    f"「{p['label']}」当前占比 {p['actual_pct']:.1f}%，高于目标 {p['target_pct']:.1f}%（超出 +{p['diff_pct']:.1f}%），"
                    f"暂缓加仓该类资产，通过新增定投向低配仓位倾斜即可自然再平衡。"
                )

        growth_swr_annual = us_gro_val * growth_swr_rate
        combined_annual_passive = annual_net_cny + growth_swr_annual
        combined_monthly_passive = combined_annual_passive / 12.0
        combined_freedom_ratio = (combined_annual_passive / annual_expense) * 100.0

        summary = PortfolioSummary(
            holdings_count=len(df),
            fx_rate_usd_cny=round(fx_rate, 4),
            total_cost_cny=round(total_cost_cny, 2),
            total_market_value_cny=round(total_mv_cny, 2),
            total_market_value_usd=round(total_mv_usd, 2),
            unrealized_pnl_cny=round(pnl_cny, 2),
            unrealized_pnl_pct=round(pnl_pct, 2),
            annual_gross_div_cny=round(annual_gross_cny, 2),
            annual_net_div_cny=round(annual_net_cny, 2),
            monthly_net_div_cny=round(monthly_net_cny, 2),
            weighted_current_yield_net_pct=round(weighted_cy_net, 2),
            weighted_yoc_net_pct=round(weighted_yoc_net, 2),
            annual_expense_cny=round(annual_expense, 2),
            monthly_expense_cny=round(monthly_expense, 2),
            freedom_ratio_pct=round(freedom_ratio, 2),
            monthly_gap_cny=round(monthly_gap, 2),
            required_capital_cny=round(required_capital, 2),
            additional_capital_needed_cny=round(additional_needed, 2),
            cn_value_cny=round(float(cn_sub["market_value_cny"].sum()), 2),
            us_value_cny=round(float(us_sub["market_value_cny"].sum()), 2),
            cn_net_div_cny=round(float(cn_sub["annual_net_div_cny"].sum()), 2),
            us_net_div_cny=round(float(us_sub["annual_net_div_cny"].sum()), 2),
            cn_dividend_value_cny=round(cn_div_val, 2),
            us_dividend_value_cny=round(us_div_val, 2),
            us_growth_value_cny=round(us_gro_val, 2),
            growth_swr_rate=growth_swr_rate,
            growth_swr_annual_cny=round(growth_swr_annual, 2),
            combined_annual_passive_cny=round(combined_annual_passive, 2),
            combined_monthly_passive_cny=round(combined_monthly_passive, 2),
            combined_freedom_ratio_pct=round(combined_freedom_ratio, 2),
            rebalance_threshold_pct=rebal_thresh,
            pillar_allocation=pillar_allocation,
            rebalance_alerts=rebalance_alerts,
        )
        return df, summary

    @staticmethod
    def simulate_freedom_trajectory(
        current_value_cny: float,
        net_yield_pct: float,
        annual_expense_cny: float,
        annual_new_investment_cny: float,
        dividend_growth_rate: float = 0.05,
        inflation_rate: float = 0.02,
        reinvest_dividends: bool = True,
        max_years: int = 30,
    ) -> tuple[pd.DataFrame, int | None]:
        """Simulate year-by-year dividend compounding until reaching 100% financial freedom."""
        start_year = datetime.now().year
        y_rate = max(0.005, float(net_yield_pct) / 100.0)
        cap = max(0.0, float(current_value_cny))
        exp = max(1.0, float(annual_expense_cny))
        new_inv = max(0.0, float(annual_new_investment_cny))
        div_g = float(dividend_growth_rate)
        inf = float(inflation_rate)

        # Track annual dividend stream directly so YoC growth + new capital reinvestment combine cleanly
        annual_div = cap * y_rate
        freedom_year: int | None = None
        rows: list[dict[str, Any]] = []

        for yr_idx in range(0, max_years + 1):
            cal_yr = start_year + yr_idx
            ratio = (annual_div / exp) * 100.0
            if freedom_year is None and ratio >= 100.0:
                freedom_year = cal_yr

            rows.append(
                {
                    "year_offset": yr_idx,
                    "calendar_year": cal_yr,
                    "portfolio_value_cny": round(cap, 0),
                    "annual_div_net_cny": round(annual_div, 0),
                    "annual_expense_cny": round(exp, 0),
                    "freedom_ratio_pct": round(ratio, 1),
                }
            )

            # Advance one year
            reinvest_amt = annual_div if reinvest_dividends else 0.0
            added_capital = new_inv + reinvest_amt
            # Existing dividend grows organically; newly added capital earns current net yield
            annual_div = annual_div * (1.0 + div_g) + added_capital * y_rate
            cap = cap * (1.0 + div_g * 0.6) + added_capital
            exp = exp * (1.0 + inf)

        return pd.DataFrame(rows), freedom_year

    def _infer_monthly_weights(
        self, market: str, symbol: str, div_df: pd.DataFrame
    ) -> dict[int, float]:
        """Infer 12-month payout distribution weights from last 2 completed years."""
        sub = div_df[div_df["symbol"] == symbol] if not div_df.empty else pd.DataFrame()
        if not sub.empty:
            if market == "CN" and "div_proc" in sub.columns:
                impl = sub[sub["div_proc"].fillna("") == "实施"]
                if not impl.empty:
                    sub = impl
            sub = sub.copy()
            sub["cash_div_pre_tax"] = pd.to_numeric(sub["cash_div_pre_tax"], errors="coerce").fillna(0.0)
            sub = sub[sub["cash_div_pre_tax"] > 0]
            if not sub.empty:
                sub["yr"] = pd.to_numeric(sub["fiscal_year"], errors="coerce")
                years = sorted([int(y) for y in sub["yr"].dropna().unique() if y <= datetime.now().year])
                recent_years = years[-2:] if len(years) >= 2 else years
                recent = sub[sub["yr"].isin(recent_years)]
                month_totals: dict[int, float] = {}
                for _, r in recent.iterrows():
                    dt_str = (
                        str(r.get("pay_date") or "").strip()
                        or str(r.get("ex_date") or "").strip()
                        or str(r.get("end_date") or "").strip()
                    )
                    parsed = pd.to_datetime(dt_str[:10], errors="coerce")
                    if pd.notna(parsed):
                        m = int(parsed.month)
                        month_totals[m] = month_totals.get(m, 0.0) + float(r["cash_div_pre_tax"])
                total_sum = sum(month_totals.values())
                if total_sum > 0:
                    return {m: val / total_sum for m, val in month_totals.items()}

        # Sensible market defaults when no pay/ex date history exists
        if market == "CN":
            return {6: 1.0}
        return {3: 0.25, 6: 0.25, 9: 0.25, 12: 0.25}

    def build_dividend_calendar(
        self, holdings_df: pd.DataFrame, fx_rate: float
    ) -> DividendCalendarData:
        """Project 12-month cashflows and gather historical/upcoming ex-div events."""
        monthly_cn = {m: 0.0 for m in range(1, 13)}
        monthly_us = {m: 0.0 for m in range(1, 13)}
        monthly_gross = {m: 0.0 for m in range(1, 13)}
        matrix_rows: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []

        if holdings_df.empty:
            totals_df = pd.DataFrame(
                {
                    "month": list(range(1, 13)),
                    "month_label": MONTH_LABELS,
                    "cn_net_cny": [0.0] * 12,
                    "us_net_cny": [0.0] * 12,
                    "total_net_cny": [0.0] * 12,
                    "total_gross_cny": [0.0] * 12,
                }
            )
            return DividendCalendarData(
                monthly_totals_df=totals_df,
                holding_monthly_matrix_df=pd.DataFrame(),
                events_df=pd.DataFrame(),
                peak_month="—",
                peak_amount_cny=0.0,
                trough_month="—",
                trough_amount_cny=0.0,
                covered_months_count=0,
            )

        cn_syms = holdings_df[holdings_df["market"] == "CN"]["symbol"].tolist()
        us_syms = holdings_df[holdings_df["market"] == "US"]["symbol"].tolist()
        div_cn = self.market_dao.get_dividend_history("CN", cn_syms) if cn_syms else pd.DataFrame()
        div_us = self.market_dao.get_dividend_history("US", us_syms) if us_syms else pd.DataFrame()

        for _, h in holdings_df.iterrows():
            mkt = str(h["market"])
            sym = str(h["symbol"])
            name = str(h["name"])
            shares = float(h["shares"])
            tax_rate = float(h["tax_rate_pct"]) / 100.0
            ccy_to_cny = 1.0 if mkt == "CN" else fx_rate
            annual_net_cny = float(h["annual_net_div_cny"])
            annual_gross_cny = float(h["annual_gross_div_cny"])
            div_df = div_cn if mkt == "CN" else div_us

            weights = self._infer_monthly_weights(mkt, sym, div_df)
            row_entry: dict[str, Any] = {
                "market": mkt,
                "symbol": sym,
                "name": name,
                "年度净股息(¥)": round(annual_net_cny, 2),
            }
            for m in range(1, 13):
                w = weights.get(m, 0.0)
                m_net = annual_net_cny * w
                m_gross = annual_gross_cny * w
                row_entry[f"{m}月"] = round(m_net, 2)
                monthly_gross[m] += m_gross
                if mkt == "CN":
                    monthly_cn[m] += m_net
                else:
                    monthly_us[m] += m_net
            matrix_rows.append(row_entry)

            # Collect recent/upcoming dividend events for this holding
            sym_divs = div_df[div_df["symbol"] == sym] if not div_df.empty else pd.DataFrame()
            if not sym_divs.empty:
                for _, dr in sym_divs.head(6).iterrows():
                    dps = to_float(dr.get("cash_div_pre_tax"), 0.0) or 0.0
                    if dps <= 0:
                        continue
                    est_net_cny = shares * dps * (1.0 - tax_rate) * ccy_to_cny
                    events.append(
                        {
                            "market": mkt,
                            "symbol": sym,
                            "name": name,
                            "fiscal_year": str(dr.get("fiscal_year") or ""),
                            "div_proc": str(dr.get("div_proc") or "实施"),
                            "ex_date": str(dr.get("ex_date") or ""),
                            "pay_date": str(dr.get("pay_date") or ""),
                            "dps_pre_tax": round(dps, 4),
                            "currency": "CNY" if mkt == "CN" else "USD",
                            "est_holding_net_cny": round(est_net_cny, 2),
                        }
                    )

        totals_rows = []
        for m in range(1, 13):
            tot_net = monthly_cn[m] + monthly_us[m]
            totals_rows.append(
                {
                    "month": m,
                    "month_label": f"{m}月",
                    "cn_net_cny": round(monthly_cn[m], 2),
                    "us_net_cny": round(monthly_us[m], 2),
                    "total_net_cny": round(tot_net, 2),
                    "total_gross_cny": round(monthly_gross[m], 2),
                }
            )
        totals_df = pd.DataFrame(totals_rows)

        peak_row = totals_df.loc[totals_df["total_net_cny"].idxmax()]
        trough_row = totals_df.loc[totals_df["total_net_cny"].idxmin()]

        settings = self.settings_dao.get_freedom_settings()
        monthly_exp = float(settings.get("annual_expense_cny", 120000.0)) / 12.0
        covered_months = int((totals_df["total_net_cny"] >= monthly_exp).sum())

        events_df = pd.DataFrame(events)
        if not events_df.empty:
            events_df["sort_dt"] = events_df["pay_date"].replace("", pd.NA).fillna(events_df["ex_date"])
            events_df = events_df.sort_values("sort_dt", ascending=False).drop(columns=["sort_dt"]).reset_index(drop=True)

        return DividendCalendarData(
            monthly_totals_df=totals_df,
            holding_monthly_matrix_df=pd.DataFrame(matrix_rows),
            events_df=events_df,
            peak_month=str(peak_row["month_label"]),
            peak_amount_cny=float(peak_row["total_net_cny"]),
            trough_month=str(trough_row["month_label"]),
            trough_amount_cny=float(trough_row["total_net_cny"]),
            covered_months_count=covered_months,
        )
