"""12-month Dividend Cashflow Calendar page UI."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from core.portfolio_analytics import PortfolioAnalytics
from data_providers.fx_client import FXClient
from db.dao import SettingsDAO


def render_calendar_page(
    settings_dao: SettingsDAO,
    analytics: PortfolioAnalytics,
    fx_client: FXClient,
) -> None:
    """Render the 12-month projected cashflow calendar and ex-dividend event table."""
    st.title("📅 月度分红现金流日历")
    st.caption("基于各持仓近两年真实派息/除息月份分布，预测未来12个月税后月度现金流与淡旺季错峰情况")

    freedom_settings = settings_dao.get_freedom_settings()
    fx_info = fx_client.get_usd_cny_rate(force_refresh=False)
    holdings_df, summary = analytics.analyze_portfolio(
        freedom_settings=freedom_settings,
        fx_rate_override=float(fx_info["rate"]),
    )

    if holdings_df.empty:
        st.info("当前尚无持仓记录，请先前往「🕊️ 个人持仓与财务自由」导入示例组合或添加持仓。")
        return

    cal = analytics.build_dividend_calendar(holdings_df, fx_rate=summary.fx_rate_usd_cny)
    totals = cal.monthly_totals_df

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("月均税后分红", f"¥{summary.monthly_net_div_cny:,.0f}")
    k2.metric("峰值月份", f"{cal.peak_month} (¥{cal.peak_amount_cny:,.0f})")
    k3.metric("低谷月份", f"{cal.trough_month} (¥{cal.trough_amount_cny:,.0f})")
    k4.metric("覆盖月度生活费月份", f"{cal.covered_months_count} / 12 个月")

    # Stacked bar chart (CN vs US) + horizontal monthly expense reference line
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=totals["month_label"],
            y=totals["cn_net_cny"],
            name="A股税后分红 (CNY)",
            marker_color="#0F766E",
        )
    )
    fig.add_trace(
        go.Bar(
            x=totals["month_label"],
            y=totals["us_net_cny"],
            name="美股税后分红 (折合CNY)",
            marker_color="#0284C7",
        )
    )
    fig.add_hline(
        y=summary.monthly_expense_cny,
        line_dash="dash",
        line_color="#DC2626",
        annotation_text=f"月度生活支出线 ¥{summary.monthly_expense_cny:,.0f}",
        annotation_position="top right",
    )
    fig.update_layout(
        barmode="stack",
        title="未来12个月税后现金流分布 (A股 + 美股错峰互补)",
        xaxis_title="月份",
        yaxis_title="预计税后到账 (CNY)",
        height=400,
        hovermode="x unified",
        margin=dict(l=20, r=20, t=50, b=20),
    )
    st.plotly_chart(fig, width="stretch")

    # Holding x Month matrix
    st.subheader("📊 持仓月度现金流矩阵 (单位: ¥ CNY)")
    if not cal.holding_monthly_matrix_df.empty:
        matrix = cal.holding_monthly_matrix_df.rename(
            columns={"market": "市场", "symbol": "代码", "name": "名称"}
        )
        st.dataframe(matrix, width="stretch", hide_index=True)

    # Historical & recent dividend events
    st.subheader("🗓️ 近期派息与除息记录明细")
    if not cal.events_df.empty:
        ev = cal.events_df.rename(
            columns={
                "market": "市场",
                "symbol": "代码",
                "name": "名称",
                "fiscal_year": "分红年度",
                "div_proc": "进度",
                "ex_date": "除权除息日",
                "pay_date": "派息日",
                "dps_pre_tax": "每股税前分红",
                "currency": "原币种",
                "est_holding_net_cny": "按当前股数税后估算(¥)",
            }
        )
        st.dataframe(ev, width="stretch", hide_index=True, height=340)
    else:
        st.info("暂无分红明细事件，请先刷新持仓标的数据。")
