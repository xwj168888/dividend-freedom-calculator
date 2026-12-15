"""Portfolio & Financial Freedom tracking page UI."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import config
from core.portfolio_analytics import PortfolioAnalytics
from data_providers.fx_client import FXClient
from data_providers.tushare_client import TushareClient, normalize_cn_symbol
from data_providers.us_yfinance_client import USYFinanceClient
from db.dao import PortfolioDAO, SettingsDAO


def render_portfolio_page(
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    analytics: PortfolioAnalytics,
    ts_client: TushareClient | None,
    us_client: USYFinanceClient,
    fx_client: FXClient,
) -> None:
    """Render the Financial Freedom dashboard, holdings CRUD, charts, and DRIP simulator."""
    st.title("🕊️ 个人持仓与财务自由追踪")

    freedom_settings = settings_dao.get_freedom_settings()
    fx_info = fx_client.get_usd_cny_rate(force_refresh=False)

    # Top action bar
    a1, a2, a3 = st.columns([1.4, 1.4, 2.2])
    with a1:
        if st.button("🔄 刷新全部持仓行情与分红", width="stretch", type="primary"):
            holdings = portfolio_dao.list_holdings()
            fx_client.get_usd_cny_rate(force_refresh=True)
            cn_syms = list({h["symbol"] for h in holdings if h["market"] == "CN"})
            us_syms = list({h["symbol"] for h in holdings if h["market"] == "US"})
            with st.spinner("正在同步持仓标的最新行情、分红与汇率..."):
                if cn_syms and ts_client:
                    ts_client.sync_daily_basic_all(force_refresh=True)
                    ts_client.sync_stock_details(cn_syms, force_refresh=True)
                if us_syms:
                    us_client.sync_symbols(us_syms, force_refresh=True)
            st.success("全部持仓数据已刷新！")
            st.rerun()

    with a2:
        existing = portfolio_dao.list_holdings()
        if not existing:
            if st.button("✨ 一键导入示例组合 (A+美股)", width="stretch"):
                portfolio_dao.bulk_add_holdings(config.SAMPLE_PORTFOLIO_HOLDINGS)
                with st.spinner("正在拉取示例组合行情与分红数据..."):
                    cn_s = [h["symbol"] for h in config.SAMPLE_PORTFOLIO_HOLDINGS if h["market"] == "CN"]
                    us_s = [h["symbol"] for h in config.SAMPLE_PORTFOLIO_HOLDINGS if h["market"] == "US"]
                    if ts_client and cn_s:
                        ts_client.sync_stock_basic(force_refresh=False)
                        ts_client.sync_daily_basic_all(force_refresh=False)
                        ts_client.sync_stock_details(cn_s, force_refresh=False)
                    if us_s:
                        us_client.sync_symbols(us_s, force_refresh=False)
                st.success("已导入 6 只示例持仓并同步数据！")
                st.rerun()
        else:
            st.caption(
                f"实时汇率: 1 USD = {fx_info['rate']:.4f} CNY ({fx_info['source']})"
            )

    with a3:
        st.caption(
            f"当前年度生活支出目标: ¥{freedom_settings['annual_expense_cny']:,.0f} "
            f"(月均 ¥{freedom_settings['annual_expense_cny'] / 12:,.0f})"
        )

    holdings_df, lots_df, summary = analytics.analyze_portfolio_detailed(freedom_settings=freedom_settings)

    # Financial Freedom Hero Dashboard (Dual-Metric Progress Bars)
    col_gauge, col_kpis = st.columns([1.15, 2.35])
    with col_gauge:
        gauge_max = max(100.0, round(max(summary.freedom_ratio_pct, summary.combined_freedom_ratio_pct) * 1.2, 0))
        fig_gauge = go.Figure(
            go.Indicator(
                mode="gauge+number+delta",
                value=summary.freedom_ratio_pct,
                number={"suffix": "%", "font": {"size": 32}},
                delta={"reference": 100, "suffix": "% 距100%纯股息自由"},
                title={"text": "口径一：纯股息自由度"},
                gauge={
                    "axis": {"range": [0, gauge_max]},
                    "bar": {"color": "#0F766E"},
                    "steps": [
                        {"range": [0, 30], "color": "#FEE2E2"},
                        {"range": [30, 70], "color": "#FEF3C7"},
                        {"range": [70, 100], "color": "#D1FAE5"},
                        {"range": [100, gauge_max], "color": "#A7F3D0"},
                    ],
                    "threshold": {
                        "line": {"color": "#DC2626", "width": 3},
                        "thickness": 0.8,
                        "value": 100,
                    },
                },
            )
        )
        fig_gauge.update_layout(height=250, margin=dict(l=20, r=20, t=42, b=5))
        st.plotly_chart(fig_gauge, width="stretch")

    with col_kpis:
        k1, k2, k3 = st.columns(3)
        k1.metric(
            "总资产市值 (折合CNY)",
            f"¥{summary.total_market_value_cny:,.0f}",
            f"浮动盈亏 ¥{summary.unrealized_pnl_cny:+,.0f} ({summary.unrealized_pnl_pct:+.2f}%)",
        )
        k2.metric(
            "口径一：纯税后年股息",
            f"¥{summary.annual_net_div_cny:,.0f}",
            f"月均 ¥{summary.monthly_net_div_cny:,.0f} | 税前 ¥{summary.annual_gross_div_cny:,.0f}",
        )
        k3.metric(
            f"口径二：综合被动年收入 (含{summary.growth_swr_rate * 100:.1f}% SWR)",
            f"¥{summary.combined_annual_passive_cny:,.0f}",
            f"月均 ¥{summary.combined_monthly_passive_cny:,.0f} (成长折算 ¥{summary.growth_swr_annual_cny:,.0f})",
        )

        k4, k5, k6 = st.columns(3)
        k4.metric("加权税后股息率 (现价)", f"{summary.weighted_current_yield_net_pct:.2f}%")
        k5.metric("加权税后成本股息率 (YoC)", f"{summary.weighted_yoc_net_pct:.2f}%")
        k6.metric(
            "距纯股息自由还需增资",
            f"¥{summary.additional_capital_needed_cny:,.0f}",
            f"目标本金 ¥{summary.required_capital_cny:,.0f}",
        )

        # Dual Progress Bars
        p_col1, p_col2 = st.columns(2)
        with p_col1:
            st.markdown(
                f"**口径一 · 纯股息现金流进度：{summary.freedom_ratio_pct:.1f}%** "
                f"(`¥{summary.annual_net_div_cny:,.0f} / ¥{summary.annual_expense_cny:,.0f}`)"
            )
            st.progress(min(1.0, max(0.0, summary.freedom_ratio_pct / 100.0)))
        with p_col2:
            st.markdown(
                f"**口径二 · 含成长仓 {summary.growth_swr_rate * 100:.1f}% SWR 综合进度：{summary.combined_freedom_ratio_pct:.1f}%** "
                f"(`¥{summary.combined_annual_passive_cny:,.0f} / ¥{summary.annual_expense_cny:,.0f}`)"
            )
            st.progress(min(1.0, max(0.0, summary.combined_freedom_ratio_pct / 100.0)))

    # Three-Pillar 80/10/10 Allocation & Rebalance Monitor
    st.markdown("---")
    st.subheader("⚖️ 三支柱资产配置与再平衡提醒 (默认 80% / 10% / 10%)")
    alloc_df = pd.DataFrame(summary.pillar_allocation)
    if not alloc_df.empty:
        pa1, pa2 = st.columns([1.3, 1.2])
        with pa1:
            melt_alloc = alloc_df[["label", "actual_pct", "target_pct"]].melt(
                id_vars=["label"],
                var_name="口径",
                value_name="占比(%)",
            )
            melt_alloc["口径"] = melt_alloc["口径"].map(
                {"actual_pct": "当前实际占比(%)", "target_pct": "目标占比(%)"}
            )
            fig_alloc = px.bar(
                melt_alloc,
                x="label",
                y="占比(%)",
                color="口径",
                barmode="group",
                title="三支柱资产实际占比 vs 目标配比",
                color_discrete_sequence=["#0F766E", "#64748B"],
            )
            fig_alloc.update_layout(height=280, margin=dict(l=15, r=15, t=40, b=15))
            st.plotly_chart(fig_alloc, width="stretch")

        with pa2:
            disp_alloc = alloc_df[["label", "actual_value_cny", "actual_pct", "target_pct", "diff_pct", "status"]].rename(
                columns={
                    "label": "资产支柱",
                    "actual_value_cny": "当前市值(¥)",
                    "actual_pct": "实际(%)",
                    "target_pct": "目标(%)",
                    "diff_pct": "偏离(%)",
                    "status": "状态",
                }
            )
            st.dataframe(disp_alloc, width="stretch", hide_index=True)

            if holdings_df.empty:
                st.info("当前尚无持仓，建议先按目标配比（A股红利低波 / 美股股息贵族 / 美股优质成长）分批建仓。")
            elif summary.rebalance_alerts:
                for msg in summary.rebalance_alerts:
                    st.warning(f"🔔 {msg}")
            else:
                st.success(f"✅ 当前三类资产均在目标配比 ±{summary.rebalance_threshold_pct:.1f}% 合理区间内，无需强制再平衡。")

    # Holdings CRUD Section
    with st.expander("➕ 添加新持仓", expanded=holdings_df.empty):
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns(4)
            h_market = c1.selectbox(
                "市场",
                ["CN", "US"],
                format_func=lambda m: "A股 (CN)" if m == "CN" else "美股 (US)",
                key="add_h_market",
            )
            h_symbol = c2.text_input("股票代码 (如 600900 或 SCHD)", key="add_h_symbol")
            h_name = c3.text_input("名称 (可留空自动获取)", key="add_h_name")
            h_shares = c4.number_input("持有股数", min_value=0.01, value=1000.0, step=100.0, key="add_h_shares")

            c5, c6, c7, c8 = st.columns(4)
            h_cost = c5.number_input("持仓均价 (原币种)", min_value=0.001, value=25.0, step=0.5, key="add_h_cost")
            h_date = c6.date_input("建仓日期 (决定A股分红税档)", value=date(2025, 1, 15), key="add_h_date")
            h_acct = c7.text_input("账户名称", value="主红利账户", key="add_h_acct")
            if h_market == "US":
                default_us_cat = config.infer_default_asset_category("US", h_symbol)
                us_cat_opts = ["US_DIVIDEND", "US_GROWTH"]
                h_asset_cat = c8.selectbox(
                    "美股资产分类",
                    options=us_cat_opts,
                    index=us_cat_opts.index(default_us_cat if default_us_cat in us_cat_opts else "US_DIVIDEND"),
                    format_func=lambda k: config.ASSET_CATEGORY_LABELS[k],
                    key="add_h_asset_cat",
                )
            else:
                h_asset_cat = "CN_DIVIDEND"
                c8.text_input("资产分类", value="A股红利低波", disabled=True, key="add_h_asset_cat_cn")

            n1, n2 = st.columns([2.6, 1.4])
            h_notes = n1.text_input("备注 (可选)", key="add_h_notes")
            h_tax_ovr = (
                n2.number_input(
                    "美股税率覆盖(% 0=用全局10%)",
                    min_value=0.0,
                    max_value=50.0,
                    value=0.0,
                    step=1.0,
                    key="add_h_tax_ovr",
                )
                if h_market == "US"
                else 0.0
            )

            est_cost_native = float(h_shares) * float(h_cost)
            if h_market == "CN":
                st.info(
                    f"💰 预计买入总金额：**¥{est_cost_native:,.2f}**"
                    f"（约 **{est_cost_native / 10000.0:.2f} 万元**）"
                )
            else:
                fx_r = float(fx_info["rate"])
                est_cost_cny = est_cost_native * fx_r
                st.info(
                    f"💰 预计买入总金额：**${est_cost_native:,.2f}**"
                    f"（按当前汇率 {fx_r:.4f} 折合 **¥{est_cost_cny:,.2f}**，约 **{est_cost_cny / 10000.0:.2f} 万元**）"
                )

            if st.button("✅ 添加持仓并同步最新数据", type="primary", key="add_holding_submit_btn"):
                norm_sym = (
                    normalize_cn_symbol(h_symbol)
                    if h_market == "CN"
                    else h_symbol.upper().strip()
                )
                if not norm_sym:
                    st.error("请输入有效的股票代码。")
                else:
                    with st.spinner(f"正在同步 {norm_sym} 数据..."):
                        try:
                            if h_market == "CN" and ts_client:
                                norm_sym = ts_client.sync_single_stock(norm_sym, force_refresh=True)
                            elif h_market == "US":
                                norm_sym = us_client.sync_single_stock(norm_sym, force_refresh=True)
                        except Exception as exc:
                            st.warning(f"数据自动同步未完全成功 ({exc})，已先保存持仓记录。")

                    ovr_val = (h_tax_ovr / 100.0) if (h_market == "US" and h_tax_ovr > 0) else None
                    portfolio_dao.add_holding(
                        market=h_market,
                        symbol=norm_sym,
                        name=h_name or norm_sym,
                        shares=float(h_shares),
                        avg_cost=float(h_cost),
                        buy_date=h_date.strftime("%Y-%m-%d"),
                        account_name=h_acct,
                        notes=h_notes,
                        us_tax_rate_override=ovr_val,
                        asset_category=h_asset_cat,
                    )
                    st.success(f"已添加持仓 {norm_sym}！")
                    st.rerun()

    if not holdings_df.empty:
        st.subheader("📋 持仓明细与红利税负状态")
        if len(lots_df) > len(holdings_df):
            st.caption(
                f"已自动按代码合并展示：共 {len(holdings_df)} 只标的，合并自 {len(lots_df)} 笔买入记录；"
                "红利税按各批次持股天数独立计税后汇总。"
            )
        disp_cols = [
            "market",
            "asset_category_label",
            "symbol",
            "name",
            "lot_count",
            "shares",
            "avg_cost",
            "current_price",
            "cost_cny",
            "market_value_cny",
            "pnl_pct",
            "holding_days",
            "tax_tier_label",
            "days_to_next_tier",
            "current_yield_net_pct",
            "yoc_net_pct",
            "annual_net_div_cny",
            "account_name",
        ]
        disp = holdings_df[disp_cols].rename(
            columns={
                "market": "市场",
                "asset_category_label": "资产分类",
                "symbol": "代码",
                "name": "名称",
                "lot_count": "笔数",
                "shares": "股数",
                "avg_cost": "成本价",
                "current_price": "现价",
                "cost_cny": "投入成本(¥)",
                "market_value_cny": "市值(¥)",
                "pnl_pct": "盈亏(%)",
                "holding_days": "持有(天)",
                "tax_tier_label": "红利税档位",
                "days_to_next_tier": "距降税(天)",
                "current_yield_net_pct": "税后现价股息率(%)",
                "yoc_net_pct": "税后YoC(%)",
                "annual_net_div_cny": "年税后股息(¥)",
                "account_name": "账户",
            }
        )
        st.dataframe(disp, width="stretch", hide_index=True)

        # Export CSV + Manage existing holdings
        e1, e2 = st.columns([1.2, 2.8])
        with e1:
            csv_bytes = disp.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "📥 导出持仓明细 CSV",
                data=csv_bytes,
                file_name=f"dividend_portfolio_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                width="stretch",
            )
        with e2:
            with st.expander("✏️ 编辑或删除分批买入记录", expanded=False):
                holding_opts = {
                    int(r["id"]): (
                        f"[{r['market']}] {r['symbol']} {r['name']} | "
                        f"{r['buy_date']} 买入 {r['shares']:g}股 @ {r['avg_cost']} ({r['tax_tier_label']})"
                    )
                    for _, r in lots_df.iterrows()
                }
                sel_id = st.selectbox(
                    "选择要操作的持仓记录",
                    options=list(holding_opts.keys()),
                    format_func=lambda k: holding_opts[k],
                )
                sel_row = lots_df[lots_df["id"] == sel_id].iloc[0]
                ed1, ed2, ed3, ed4, ed5 = st.columns(5)
                new_shares = ed1.number_input("新股数", min_value=0.01, value=float(sel_row["shares"]), key=f"ed_shares_{sel_id}")
                new_cost = ed2.number_input("新均价", min_value=0.001, value=float(sel_row["avg_cost"]), key=f"ed_cost_{sel_id}")
                try:
                    cur_bd = datetime.strptime(str(sel_row["buy_date"])[:10], "%Y-%m-%d").date()
                except ValueError:
                    cur_bd = date.today()
                new_bd = ed3.date_input("建仓日期", value=cur_bd, key=f"ed_bd_{sel_id}")
                new_acct = ed4.text_input("账户", value=str(sel_row["account_name"]), key=f"ed_acct_{sel_id}")
                if str(sel_row["market"]) == "US":
                    us_cat_opts = ["US_DIVIDEND", "US_GROWTH"]
                    cur_cat = str(sel_row.get("asset_category") or "US_DIVIDEND")
                    if cur_cat not in us_cat_opts:
                        cur_cat = "US_DIVIDEND"
                    new_cat = ed5.selectbox(
                        "资产分类",
                        options=us_cat_opts,
                        index=us_cat_opts.index(cur_cat),
                        format_func=lambda k: config.ASSET_CATEGORY_LABELS[k],
                        key=f"ed_cat_{sel_id}",
                    )
                else:
                    new_cat = "CN_DIVIDEND"
                    ed5.text_input("资产分类", value="A股红利低波", disabled=True, key=f"ed_cat_cn_{sel_id}")

                new_total_native = float(new_shares) * float(new_cost)
                sel_mkt = str(sel_row["market"])
                ccy = "¥" if sel_mkt == "CN" else "$"
                cny_val = new_total_native if sel_mkt == "CN" else new_total_native * float(fx_info["rate"])
                st.caption(
                    f"💰 修改后总成本：**{ccy}{new_total_native:,.2f}**"
                    f"（折合人民币约 **¥{cny_val:,.2f}**，即 **{cny_val / 10000.0:.2f} 万元**）"
                )

                ub1, ub2 = st.columns(2)
                if ub1.button("💾 保存修改", width="stretch"):
                    portfolio_dao.update_holding(
                        sel_id,
                        shares=float(new_shares),
                        avg_cost=float(new_cost),
                        buy_date=new_bd.strftime("%Y-%m-%d"),
                        account_name=new_acct,
                        asset_category=new_cat,
                    )
                    st.success("持仓已更新！")
                    st.rerun()
                if ub2.button("🗑️ 删除该持仓", width="stretch"):
                    portfolio_dao.delete_holding(sel_id)
                    st.warning("持仓已删除。")
                    st.rerun()

        # Portfolio Charts
        st.markdown("---")
        ch1, ch2, ch3 = st.columns(3)
        with ch1:
            mkt_alloc = holdings_df.groupby("market", as_index=False)["market_value_cny"].sum()
            mkt_alloc["market_label"] = mkt_alloc["market"].map({"CN": "A股 (CNY)", "US": "美股 (USD)"})
            fig_pie = px.pie(
                mkt_alloc,
                names="market_label",
                values="market_value_cny",
                hole=0.48,
                title="跨市场资产分布 (CNY)",
                color_discrete_sequence=["#0F766E", "#0284C7"],
            )
            fig_pie.update_layout(height=320, margin=dict(l=15, r=15, t=40, b=15))
            st.plotly_chart(fig_pie, width="stretch")

        with ch2:
            ind_alloc = (
                holdings_df.groupby("industry", as_index=False)["annual_net_div_cny"]
                .sum()
                .sort_values("annual_net_div_cny", ascending=True)
            )
            fig_ind = px.bar(
                ind_alloc,
                x="annual_net_div_cny",
                y="industry",
                orientation="h",
                title="分行业年税后股息贡献 (¥)",
                labels={"annual_net_div_cny": "年税后股息 (¥)", "industry": "行业/板块"},
                color_discrete_sequence=["#0D9488"],
            )
            fig_ind.update_layout(height=320, margin=dict(l=15, r=15, t=40, b=15))
            st.plotly_chart(fig_ind, width="stretch")

        with ch3:
            yoc_df = holdings_df[["symbol", "current_yield_net_pct", "yoc_net_pct"]].melt(
                id_vars=["symbol"],
                var_name="类型",
                value_name="股息率(%)",
            )
            yoc_df["类型"] = yoc_df["类型"].map(
                {"current_yield_net_pct": "税后现价股息率", "yoc_net_pct": "税后成本股息率(YoC)"}
            )
            fig_yoc = px.bar(
                yoc_df,
                x="symbol",
                y="股息率(%)",
                color="类型",
                barmode="group",
                title="持仓成本股息率 (YoC) vs 现价股息率",
                color_discrete_sequence=["#64748B", "#0F766E"],
            )
            fig_yoc.update_layout(height=320, margin=dict(l=15, r=15, t=40, b=15))
            st.plotly_chart(fig_yoc, width="stretch")

    # Financial Freedom Compounding Simulator
    st.markdown("---")
    st.subheader("🚀 财务自由复利推演器 (DRIP + 年度定投)")
    s1, s2, s3, s4, s5 = st.columns(5)
    sim_expense = s1.number_input(
        "目标年生活费 (¥)",
        min_value=12000.0,
        max_value=5000000.0,
        value=float(freedom_settings.get("annual_expense_cny", 120000.0)),
        step=12000.0,
    )
    sim_new_inv = s2.number_input(
        "每年新增定投 (¥)",
        min_value=0.0,
        max_value=5000000.0,
        value=float(freedom_settings.get("annual_new_investment_cny", 60000.0)),
        step=10000.0,
    )
    sim_div_g = s3.slider(
        "股息年增长率 (%)",
        0.0,
        15.0,
        float(freedom_settings.get("expected_dividend_growth_rate", 0.05) * 100.0),
        0.5,
    ) / 100.0
    sim_inf = s4.slider(
        "生活支出通胀率 (%)",
        0.0,
        8.0,
        float(freedom_settings.get("inflation_rate", 0.02) * 100.0),
        0.5,
    ) / 100.0
    sim_us_tax = s5.slider(
        "美股默认预扣税 (%)",
        0.0,
        30.0,
        float(freedom_settings.get("us_withholding_tax_rate", 0.10) * 100.0),
        1.0,
    ) / 100.0

    st.markdown("**三支柱配比与成长资产安全提取率设置**")
    p1, p2, p3, p4, p5 = st.columns(5)
    t_cn_div = p1.number_input(
        "A股红利目标 (%)",
        0.0,
        100.0,
        float(freedom_settings.get("target_alloc_cn_dividend", 80.0)),
        5.0,
        key="set_target_cn_div",
    )
    t_us_div = p2.number_input(
        "美股股息贵族目标 (%)",
        0.0,
        100.0,
        float(freedom_settings.get("target_alloc_us_dividend", 10.0)),
        5.0,
        key="set_target_us_div",
    )
    t_us_gro = p3.number_input(
        "美股优质成长目标 (%)",
        0.0,
        100.0,
        float(freedom_settings.get("target_alloc_us_growth", 10.0)),
        5.0,
        key="set_target_us_gro",
    )
    t_rebal = p4.number_input(
        "再平衡偏离阈值 (±%)",
        1.0,
        20.0,
        float(freedom_settings.get("rebalance_threshold_pct", 3.0)),
        0.5,
        key="set_rebal_thresh",
    )
    t_swr = p5.slider(
        "成长仓安全提取率 SWR (%)",
        1.0,
        8.0,
        float(freedom_settings.get("growth_swr_rate", 0.04) * 100.0),
        0.5,
        key="set_growth_swr",
    ) / 100.0

    target_sum = t_cn_div + t_us_div + t_us_gro
    if abs(target_sum - 100.0) > 0.1:
        st.warning(f"三支柱目标配比当前之和为 {target_sum:.1f}%，建议调整使总和等于 100%。")

    sc1, sc2 = st.columns([1.5, 1])
    sim_reinvest = sc1.checkbox(
        "开启股息再投资 (DRIP)",
        value=bool(freedom_settings.get("reinvest_dividends", True)),
    )
    if sc2.button("💾 保存以上财务自由参数", width="stretch"):
        freedom_settings.update(
            {
                "annual_expense_cny": float(sim_expense),
                "annual_new_investment_cny": float(sim_new_inv),
                "expected_dividend_growth_rate": float(sim_div_g),
                "inflation_rate": float(sim_inf),
                "us_withholding_tax_rate": float(sim_us_tax),
                "reinvest_dividends": bool(sim_reinvest),
                "target_alloc_cn_dividend": float(t_cn_div),
                "target_alloc_us_dividend": float(t_us_div),
                "target_alloc_us_growth": float(t_us_gro),
                "rebalance_threshold_pct": float(t_rebal),
                "growth_swr_rate": float(t_swr),
            }
        )
        settings_dao.save_freedom_settings(freedom_settings)
        st.success("财务自由目标与三支柱配比参数已保存！")
        st.rerun()

    base_cap = summary.total_market_value_cny if summary.total_market_value_cny > 0 else 100000.0
    base_yield = summary.weighted_current_yield_net_pct if summary.weighted_current_yield_net_pct > 0 else 4.5
    traj_df, freedom_year = analytics.simulate_freedom_trajectory(
        current_value_cny=base_cap,
        net_yield_pct=base_yield,
        annual_expense_cny=sim_expense,
        annual_new_investment_cny=sim_new_inv,
        dividend_growth_rate=sim_div_g,
        inflation_rate=sim_inf,
        reinvest_dividends=sim_reinvest,
        max_years=30,
    )

    if freedom_year:
        st.success(f"🎉 按当前组合净股息率 ({base_yield:.2f}%) 与定投复利假设，预计在 **{freedom_year} 年** 达成 100% 财务自由！")
    else:
        st.info("30年模拟周期内尚未完全覆盖通胀调整后的生活支出，可考虑增加年度定投或提升高息资产比例。")

    fig_sim = go.Figure()
    fig_sim.add_trace(
        go.Scatter(
            x=traj_df["calendar_year"],
            y=traj_df["annual_div_net_cny"],
            mode="lines+markers",
            name="预期税后年股息 (¥)",
            line=dict(color="#0F766E", width=3),
            fill="tozeroy",
            fillcolor="rgba(15, 118, 110, 0.12)",
        )
    )
    fig_sim.add_trace(
        go.Scatter(
            x=traj_df["calendar_year"],
            y=traj_df["annual_expense_cny"],
            mode="lines",
            name="通胀后年度生活支出 (¥)",
            line=dict(color="#DC2626", width=2, dash="dash"),
        )
    )
    fig_sim.update_layout(
        title="30年被动收入与生活支出交叉曲线",
        xaxis_title="年份",
        yaxis_title="金额 (CNY)",
        height=370,
        hovermode="x unified",
        margin=dict(l=20, r=20, t=45, b=20),
    )
    st.plotly_chart(fig_sim, width="stretch")
