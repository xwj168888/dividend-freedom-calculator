"""Streamlit application entry point for A+US Dividend Freedom System."""

from __future__ import annotations

import logging
import streamlit as st

import config
from core.growth_screener import USGrowthScreener
from core.portfolio_analytics import PortfolioAnalytics
from core.screener import DividendScreener
from core.tax_engine import TaxEngine
from data_providers.fx_client import FXClient
from data_providers.tushare_client import TushareClient
from data_providers.us_yfinance_client import USYFinanceClient
from db.dao import MarketDataDAO, PortfolioDAO, SettingsDAO
from db.database import DatabaseManager
from ui.calendar_page import render_calendar_page
from ui.dictionary_page import render_dictionary_page
from ui.portfolio_page import render_portfolio_page
from ui.screener_page import render_screener_page

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

st.set_page_config(
    page_title="A股+美股长期红利与财务自由系统",
    page_icon="🕊️",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2rem;
    }
    [data-testid="stMetric"] {
        background: linear-gradient(135deg, #F8FAFC 0%, #F1F5F9 100%);
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 12px 14px;
    }
    [data-testid="stMetricLabel"] {
        font-size: 0.84rem;
        color: #475569;
    }
    [data-testid="stMetricValue"] {
        font-size: 1.45rem;
        font-weight: 700;
        color: #0F172A;
    }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


@st.cache_resource
def get_services() -> dict[str, object]:
    """Initialize backend services once per Streamlit server lifecycle."""
    db = DatabaseManager(config.DB_PATH)
    market_dao = MarketDataDAO(db)
    portfolio_dao = PortfolioDAO(db)
    settings_dao = SettingsDAO(db)
    fx_client = FXClient(market_dao)
    us_client = USYFinanceClient(market_dao, settings_dao=settings_dao)

    ts_client: TushareClient | None = None
    ts_error: str | None = None
    if config.TUSHARE_TOKEN:
        try:
            ts_client = TushareClient(market_dao, settings_dao=settings_dao)
        except Exception as exc:
            ts_error = str(exc)
    else:
        ts_error = "未配置 TUSHARE_TOKEN"

    tax_engine = TaxEngine()
    screener = DividendScreener(market_dao)
    growth_screener = USGrowthScreener(market_dao)
    analytics = PortfolioAnalytics(
        market_dao=market_dao,
        portfolio_dao=portfolio_dao,
        settings_dao=settings_dao,
        tax_engine=tax_engine,
        fx_client=fx_client,
    )
    return {
        "db": db,
        "market_dao": market_dao,
        "portfolio_dao": portfolio_dao,
        "settings_dao": settings_dao,
        "fx_client": fx_client,
        "us_client": us_client,
        "ts_client": ts_client,
        "ts_error": ts_error,
        "screener": screener,
        "growth_screener": growth_screener,
        "analytics": analytics,
    }


def main() -> None:
    svc = get_services()
    market_dao: MarketDataDAO = svc["market_dao"]  # type: ignore[assignment]
    portfolio_dao: PortfolioDAO = svc["portfolio_dao"]  # type: ignore[assignment]
    settings_dao: SettingsDAO = svc["settings_dao"]  # type: ignore[assignment]
    fx_client: FXClient = svc["fx_client"]  # type: ignore[assignment]
    us_client: USYFinanceClient = svc["us_client"]  # type: ignore[assignment]
    ts_client: TushareClient | None = svc["ts_client"]  # type: ignore[assignment]
    ts_error: str | None = svc["ts_error"]  # type: ignore[assignment]
    screener: DividendScreener = svc["screener"]  # type: ignore[assignment]
    growth_screener: USGrowthScreener = svc["growth_screener"]  # type: ignore[assignment]
    analytics: PortfolioAnalytics = svc["analytics"]  # type: ignore[assignment]

    with st.sidebar:
        st.markdown("## 🕊️ 红利财务自由系统")
        st.caption("A股 + 美股长期高股息低波追踪")

        page = st.radio(
            "功能导航",
            options=[
                "🕊️ 持仓与财务自由",
                "🎯 长期红利选股",
                "📅 分红现金流日历",
                "📖 指标与公式数据字典",
            ],
            index=0,
        )

        st.markdown("---")
        fx_info = fx_client.get_usd_cny_rate(force_refresh=False)
        fx_col1, fx_col2 = st.columns([2, 1])
        fx_col1.metric("USD/CNY", f"{fx_info['rate']:.4f}")
        with fx_col2:
            st.write("")
            if st.button("刷新", key="sidebar_fx_refresh"):
                fx_client.get_usd_cny_rate(force_refresh=True)
                st.rerun()

        if fx_info.get("is_fallback"):
            st.warning(f"汇率使用兜底/缓存 ({fx_info['source']})")

        if ts_error:
            st.error(f"Tushare 未就绪: {ts_error}")
        else:
            st.success("Tushare 2000积分客户端就绪")

        # Mini dual-metric freedom summary in sidebar
        freedom_settings = settings_dao.get_freedom_settings()
        _, summary = analytics.analyze_portfolio(
            freedom_settings=freedom_settings,
            fx_rate_override=float(fx_info["rate"]),
        )
        st.markdown("---")
        st.markdown(f"**口径一 · 纯股息自由度: {summary.freedom_ratio_pct:.1f}%**")
        st.progress(min(1.0, max(0.0, summary.freedom_ratio_pct / 100.0)))
        st.caption(
            f"年税后股息 ¥{summary.annual_net_div_cny:,.0f} / 目标 ¥{summary.annual_expense_cny:,.0f}"
        )

        st.markdown(
            f"**口径二 · 含成长 {summary.growth_swr_rate * 100:.1f}% SWR: {summary.combined_freedom_ratio_pct:.1f}%**"
        )
        st.progress(min(1.0, max(0.0, summary.combined_freedom_ratio_pct / 100.0)))
        st.caption(
            f"综合被动年收入 ¥{summary.combined_annual_passive_cny:,.0f} / 目标 ¥{summary.annual_expense_cny:,.0f}"
        )

        with st.expander("🗄️ 本地 SQLite 缓存状态", expanded=False):
            stats = market_dao.get_cache_stats()
            st.write(f"- 数据库大小: `{stats['db_size_mb']} MB`")
            st.write(f"- 持仓记录: `{stats['holdings_count']} 笔`")
            st.write(
                f"- A股缓存: `{stats['CN']['quotes_count']}` 行情 / "
                f"`{stats['CN']['financials_symbols']}` 财报"
            )
            st.write(
                f"- 美股缓存: `{stats['US']['quotes_count']}` 行情 / "
                f"`{stats['US']['financials_symbols']}` 财报"
            )

    if page == "🕊️ 持仓与财务自由":
        render_portfolio_page(
            portfolio_dao=portfolio_dao,
            settings_dao=settings_dao,
            analytics=analytics,
            ts_client=ts_client,
            us_client=us_client,
            fx_client=fx_client,
        )
    elif page == "🎯 长期红利选股":
        render_screener_page(
            market_dao=market_dao,
            portfolio_dao=portfolio_dao,
            settings_dao=settings_dao,
            screener=screener,
            growth_screener=growth_screener,
            ts_client=ts_client,
            us_client=us_client,
        )
    elif page == "📅 分红现金流日历":
        render_calendar_page(
            settings_dao=settings_dao,
            analytics=analytics,
            fx_client=fx_client,
        )
    else:
        render_dictionary_page()


if __name__ == "__main__":
    main()
