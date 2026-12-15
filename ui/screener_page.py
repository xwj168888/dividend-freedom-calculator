"""Screener page UI for CN (A-share) and US dividend & low-volatility screening."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import config
from core.growth_screener import USGrowthScreener
from core.screener import DividendScreener
from data_providers.tushare_client import TushareClient, normalize_cn_symbol
from data_providers.us_yfinance_client import USYFinanceClient
from db.dao import MarketDataDAO, PortfolioDAO, SettingsDAO


def _fmt_num_or_na(val: Any, fmt: str = "{:.2f}") -> str:
    """Format numeric value cleanly or return 'N/A' when missing."""
    if val is None or pd.isna(val):
        return "N/A"
    return fmt.format(float(val))


def _render_us_quick_add_box(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    sym: str,
    display_label: str,
    save_name: str,
    default_price: float,
    ttm_dps: float,
    key_prefix: str,
    asset_category: str = "US_GROWTH",
    default_acct: str = "美股成长仓",
) -> None:
    """Reusable 1-click add-to-portfolio box with live shares * price preview."""
    with st.container(border=True):
        st.markdown(f"**一键将 `{sym} ({display_label})` 加入我的持仓（归类为「{config.ASSET_CATEGORY_LABELS.get(asset_category, asset_category)}」）**")
        f1, f2, f3, f4 = st.columns(4)
        q_shares = f1.number_input(
            "持有股数",
            min_value=0.01,
            value=10.0,
            step=1.0,
            key=f"{key_prefix}_shares_{sym}",
        )
        q_cost = f2.number_input(
            "买入均价 ($)",
            min_value=0.01,
            value=max(0.01, float(default_price)),
            step=0.5,
            key=f"{key_prefix}_cost_{sym}",
        )
        q_date = f3.date_input("建仓日期", value=date.today(), key=f"{key_prefix}_date_{sym}")
        q_acct = f4.text_input("账户标签", value=default_acct, key=f"{key_prefix}_acct_{sym}")

        total_cost_usd = float(q_shares) * float(q_cost)
        fx_rec = market_dao.get_fx_rate("USD/CNY")
        fx_rate = float(fx_rec["rate"]) if fx_rec else config.DEFAULT_USD_CNY_FALLBACK
        total_cost_cny = total_cost_usd * fx_rate
        preview = (
            f"💰 预计买入总金额：**${total_cost_usd:,.2f}**"
            f"（按汇率 {fx_rate:.4f} 折合 **¥{total_cost_cny:,.2f}**，即 **{total_cost_cny / 10000.0:.2f} 万元**）"
        )
        if ttm_dps > 0:
            preview += f" ｜ 估算年税前分红：**${float(q_shares) * ttm_dps:,.2f}**"
        st.info(preview)

        if st.button("✅ 加入我的持仓", type="primary", key=f"{key_prefix}_btn_{sym}"):
            portfolio_dao.add_holding(
                market="US",
                symbol=sym,
                name=save_name,
                shares=float(q_shares),
                avg_cost=float(q_cost),
                buy_date=q_date.strftime("%Y-%m-%d"),
                account_name=q_acct,
                asset_category=asset_category,
            )
            st.success(f"已成功将 {sym} ({display_label}) 加入「{config.ASSET_CATEGORY_LABELS.get(asset_category, asset_category)}」持仓！")


def _render_cn_screener_tab(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    screener: DividendScreener,
    ts_client: TushareClient | None,
) -> None:
    cfg = settings_dao.get_screener_config("CN")
    weights = settings_dao.get_score_weights()

    pool_options = {
        "hs300_csidiv": "沪深300 + 中证红利成分股（快速推荐）",
        "csidiv_only": "仅中证红利指数成分股 (000922.CSI)",
        "all_a": "全A股（两阶段粗筛+深度拉取）",
    }

    col_p1, col_p2, col_p3 = st.columns([2.2, 1.3, 1.3])
    with col_p1:
        selected_pool = st.selectbox(
            "A股扫描股票池",
            options=list(pool_options.keys()),
            index=list(pool_options.keys()).index(
                cfg.get("pool", "hs300_csidiv")
                if cfg.get("pool") in pool_options
                else "hs300_csidiv"
            ),
            format_func=lambda k: pool_options[k],
            key="cn_pool_select",
        )
        cfg["pool"] = selected_pool

    with col_p2:
        inc_sync = st.button("🔄 增量更新数据", key="cn_inc_sync", width="stretch", type="primary")
    with col_p3:
        force_sync = st.button("⚡ 强制刷新缓存", key="cn_force_sync", width="stretch")

    # Custom CN ticker addition
    with st.expander("➕ 自定义补充观察标的 / 缓存状态", expanded=False):
        c1, c2 = st.columns([2, 1])
        with c1:
            new_cn_sym = st.text_input(
                "输入A股代码（支持6位数字如 600900 或 600900.SH）",
                key="cn_custom_ticker_input",
            )
        with c2:
            st.write("")
            st.write("")
            if st.button("添加并同步", key="cn_add_custom_btn", width="stretch"):
                norm = normalize_cn_symbol(new_cn_sym)
                if norm:
                    settings_dao.add_custom_ticker("CN", norm)
                    if ts_client:
                        with st.spinner(f"正在拉取 {norm} 行情与财务..."):
                            try:
                                ts_client.sync_single_stock(norm, force_refresh=True)
                                st.success(f"已添加并同步 {norm}")
                            except Exception as exc:
                                st.error(f"同步失败: {exc}")
                    st.rerun()

        custom_list = settings_dao.get_custom_tickers("CN")
        if custom_list:
            st.caption(f"当前自定义补充标的：{', '.join(custom_list)}")
            rem_sym = st.selectbox("移除自定义标的", ["(不移除)"] + custom_list, key="cn_rem_custom")
            if rem_sym != "(不移除)" and st.button("确认移除", key="cn_rem_btn"):
                settings_dao.remove_custom_ticker("CN", rem_sym)
                st.rerun()

    # Rule & weight editor
    with st.expander("⚙️ 筛选规则与五维打分权重配置", expanded=False):
        r1, r2, r3, r4 = st.columns(4)
        cfg["min_dividend_yield"] = r1.number_input(
            "最低股息率 TTM (%)", 0.0, 20.0, float(cfg.get("min_dividend_yield", 3.5)), 0.25, key="cn_min_dy"
        )
        cfg["max_dividend_yield"] = r2.number_input(
            "股息率上限防陷阱 (%)", 5.0, 50.0, float(cfg.get("max_dividend_yield", 15.0)), 0.5, key="cn_max_dy"
        )
        cfg["min_consecutive_div_years"] = r3.number_input(
            "最少连续分红年数", 0, 20, int(cfg.get("min_consecutive_div_years", 3)), 1, key="cn_min_yr"
        )
        cfg["min_roe"] = r4.number_input(
            "最低ROE (%)", -10.0, 40.0, float(cfg.get("min_roe", 8.0)), 0.5, key="cn_min_roe"
        )

        r5, r6, r7, r8 = st.columns(4)
        cfg["min_payout_ratio"] = r5.number_input(
            "最低派息率 (%)", 0.0, 80.0, float(cfg.get("min_payout_ratio", 15.0)), 5.0, key="cn_min_po"
        )
        cfg["max_payout_ratio"] = r6.number_input(
            "最高派息率 (%)", 30.0, 150.0, float(cfg.get("max_payout_ratio", 85.0)), 5.0, key="cn_max_po"
        )
        cfg["max_debt_to_assets"] = r7.number_input(
            "最高资产负债率 (% 金融豁免)", 20.0, 99.0, float(cfg.get("max_debt_to_assets", 75.0)), 5.0, key="cn_max_debt"
        )
        cfg["min_market_cap_yi"] = r8.number_input(
            "最低总市值 (亿元)", 0.0, 5000.0, float(cfg.get("min_market_cap_yi", 100.0)), 20.0, key="cn_min_mv"
        )

        r9, r10, r11, r12 = st.columns(4)
        cfg["max_pe_ttm"] = r9.number_input(
            "最高 PE (TTM)", 5.0, 100.0, float(cfg.get("max_pe_ttm", 25.0)), 1.0, key="cn_max_pe"
        )
        cfg["max_pb"] = r10.number_input(
            "最高 PB", 0.5, 20.0, float(cfg.get("max_pb", 5.0)), 0.2, key="cn_max_pb"
        )
        cfg["max_volatility"] = r11.number_input(
            "最高年化波动率 (%)", 10.0, 120.0, float(cfg.get("max_volatility", 45.0)), 2.5, key="cn_max_vol"
        )
        cfg["require_positive_fcf"] = r12.checkbox(
            "要求自由现金流 > 0 (金融豁免)", value=bool(cfg.get("require_positive_fcf", True)), key="cn_pos_fcf"
        )

        meta_df = market_dao.get_stocks_meta("CN")
        known_industries = sorted(
            set(config.CN_CLASSIC_DIVIDEND_WHITELIST)
            | set(config.CN_DEFAULT_INDUSTRY_BLACKLIST)
            | (set(meta_df["industry"].dropna().unique()) if not meta_df.empty else set())
        )
        i1, i2 = st.columns(2)
        with i1:
            cfg["industry_whitelist"] = st.multiselect(
                "行业白名单（留空表示不限制）",
                options=known_industries,
                default=[x for x in (cfg.get("industry_whitelist") or []) if x in known_industries],
                key="cn_wl",
            )
        with i2:
            cfg["industry_blacklist"] = st.multiselect(
                "行业黑名单",
                options=known_industries,
                default=[x for x in (cfg.get("industry_blacklist") or []) if x in known_industries],
                key="cn_bl",
            )

        st.markdown("**五维综合打分权重（相对权重）**")
        w1, w2, w3, w4, w5 = st.columns(5)
        weights["dividend_yield"] = w1.slider("股息率", 0, 50, int(weights.get("dividend_yield", 25)), key="cn_w1")
        weights["dividend_stability"] = w2.slider("分红持续性", 0, 50, int(weights.get("dividend_stability", 20)), key="cn_w2")
        weights["profitability_quality"] = w3.slider("ROE与盈利", 0, 50, int(weights.get("profitability_quality", 20)), key="cn_w3")
        weights["safety_cashflow"] = w4.slider("安全垫/现金流", 0, 50, int(weights.get("safety_cashflow", 15)), key="cn_w4")
        weights["valuation_low_vol"] = w5.slider("低估值与低波", 0, 50, int(weights.get("valuation_low_vol", 20)), key="cn_w5")

        b1, b2 = st.columns(2)
        if b1.button("💾 保存规则与权重", key="cn_save_cfg", width="stretch"):
            settings_dao.save_screener_config("CN", cfg)
            settings_dao.save_score_weights(weights)
            st.success("A股筛选规则与打分权重已保存！")
        if b2.button("↩️ 恢复默认规则", key="cn_reset_cfg", width="stretch"):
            settings_dao.save_screener_config("CN", config.DEFAULT_SCREENER_CONFIG["CN"])
            settings_dao.save_score_weights(config.DEFAULT_SCORE_WEIGHTS)
            st.rerun()

    # Sync execution
    if inc_sync or force_sync:
        if not ts_client:
            st.error("未检测到 TUSHARE_TOKEN，请在 .env 中配置后重启应用。")
        else:
            prog_bar = st.progress(0.0, text="准备同步 A 股数据...")
            try:
                prog_bar.progress(0.08, text="正在同步股票基础列表与最新交易日...")
                ts_client.sync_stock_basic(force_refresh=force_sync)
                ts_client.sync_daily_basic_all(force_refresh=force_sync)

                if selected_pool == "all_a":
                    prog_bar.progress(0.18, text="全A股模式：正在执行第一阶段低成本估值/股息粗筛...")
                    target_symbols = ts_client.pre_filter_all_a_symbols(cfg)
                    st.info(f"全A股第一阶段粗筛出 {len(target_symbols)} 只候选高息标的，开始按限流安全同步财务与分红详情...")
                else:
                    prog_bar.progress(0.18, text="正在获取指数成分股股票池...")
                    target_symbols = ts_client.get_pool_symbols(selected_pool, force_refresh=force_sync)

                def _cb(idx: int, total: int, sym: str, msg: str) -> None:
                    frac = 0.20 + 0.78 * (idx / max(1, total))
                    prog_bar.progress(min(0.99, frac), text=msg)

                sync_res = ts_client.sync_stock_details(
                    target_symbols,
                    force_refresh=force_sync,
                    progress_callback=_cb,
                )
                prog_bar.progress(1.0, text="A股数据同步完成！")
                st.success(
                    f"同步完成：共 {sync_res['requested']} 只，"
                    f"本次拉取 {sync_res['synced']} 只，"
                    f"命中本地缓存跳过 {sync_res['cached_skipped']} 只"
                    + (f"，失败 {len(sync_res['errors'])} 只" if sync_res["errors"] else "")
                )
            except Exception as exc:
                st.error(f"A股同步异常：{exc}")

    # Resolve symbols in local cache for screening
    if selected_pool == "all_a":
        meta_df = market_dao.get_stocks_meta("CN")
        fin_df = market_dao.get_financials("CN")
        cached_detail_syms = set(fin_df["symbol"].unique()) if not fin_df.empty else set()
        if cached_detail_syms:
            scan_symbols = sorted(cached_detail_syms)
        elif not meta_df.empty:
            scan_symbols = list(config.CN_FALLBACK_POOL)
        else:
            scan_symbols = []
    else:
        idx_syms: list[str] = []
        if selected_pool in ("csidiv_only", "hs300_csidiv"):
            idx_syms.extend(market_dao.get_index_constituents("000922.CSI"))
        if selected_pool == "hs300_csidiv":
            idx_syms.extend(market_dao.get_index_constituents("000300.SH"))
        if not idx_syms:
            # Check whatever CN symbols are already cached
            q_df = market_dao.get_market_quotes("CN")
            fin_df = market_dao.get_financials("CN")
            if not fin_df.empty:
                idx_syms = sorted(fin_df["symbol"].unique().tolist())
            elif not q_df.empty:
                idx_syms = list(config.CN_FALLBACK_POOL)
        custom = [normalize_cn_symbol(s) for s in settings_dao.get_custom_tickers("CN")]
        scan_symbols = list(dict.fromkeys(idx_syms + [c for c in custom if c]))

    if not scan_symbols:
        st.info("本地暂无该股票池缓存数据，请点击上方「🔄 增量更新数据」首次拉取数据。")
        return

    res = screener.screen("CN", scan_symbols, screener_config=cfg, weights=weights)
    _render_screener_results("CN", res, screener, portfolio_dao)


def _render_us_screener_tab(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    screener: DividendScreener,
    us_client: USYFinanceClient,
) -> None:
    cfg = settings_dao.get_screener_config("US")
    weights = settings_dao.get_score_weights()

    pool_options = {
        "dividend_aristocrats_core": "美股核心股息贵族 + 高息ETF (约32只，快速)",
        "dividend_aristocrats_sp500": "标普500 + 美股股息贵族扩展池 (约66只)",
    }

    col_p1, col_p2, col_p3 = st.columns([2.2, 1.3, 1.3])
    with col_p1:
        selected_pool = st.selectbox(
            "美股扫描股票池",
            options=list(pool_options.keys()),
            index=list(pool_options.keys()).index(
                cfg.get("pool", "dividend_aristocrats_core")
                if cfg.get("pool") in pool_options
                else "dividend_aristocrats_core"
            ),
            format_func=lambda k: pool_options[k],
            key="us_pool_select",
        )
        cfg["pool"] = selected_pool
    with col_p2:
        inc_sync = st.button("🔄 增量更新美股", key="us_inc_sync", width="stretch", type="primary")
    with col_p3:
        force_sync = st.button("⚡ 强制刷新美股", key="us_force_sync", width="stretch")

    with st.expander("➕ 手动添加美股 Ticker", expanded=False):
        c1, c2 = st.columns([2, 1])
        with c1:
            new_us_sym = st.text_input("输入美股代码（如 KO, VZ, SCHD, JEPI）", key="us_custom_input")
        with c2:
            st.write("")
            st.write("")
            if st.button("添加并同步", key="us_add_custom_btn", width="stretch"):
                sym = new_us_sym.upper().strip()
                if sym:
                    settings_dao.add_custom_ticker("US", sym)
                    with st.spinner(f"正在拉取 {sym}..."):
                        try:
                            us_client.sync_single_stock(sym, force_refresh=True)
                            st.success(f"已添加并同步 {sym}")
                        except Exception as exc:
                            st.error(f"同步失败: {exc}")
                    st.rerun()

        custom_list = settings_dao.get_custom_tickers("US")
        if custom_list:
            st.caption(f"当前自定义美股：{', '.join(custom_list)}")
            rem_sym = st.selectbox("移除自定义美股", ["(不移除)"] + custom_list, key="us_rem_custom")
            if rem_sym != "(不移除)" and st.button("确认移除", key="us_rem_btn"):
                settings_dao.remove_custom_ticker("US", rem_sym)
                st.rerun()

    with st.expander("⚙️ 美股筛选规则配置", expanded=False):
        r1, r2, r3, r4 = st.columns(4)
        cfg["min_dividend_yield"] = r1.number_input(
            "最低股息率 TTM (%)", 0.0, 15.0, float(cfg.get("min_dividend_yield", 2.0)), 0.25, key="us_min_dy"
        )
        cfg["max_dividend_yield"] = r2.number_input(
            "股息率上限防陷阱 (%)", 4.0, 30.0, float(cfg.get("max_dividend_yield", 12.0)), 0.5, key="us_max_dy"
        )
        cfg["min_consecutive_div_years"] = r3.number_input(
            "最少连续分红年数", 0, 30, int(cfg.get("min_consecutive_div_years", 5)), 1, key="us_min_yr"
        )
        cfg["min_roe"] = r4.number_input(
            "最低ROE (% ETF豁免)", -10.0, 60.0, float(cfg.get("min_roe", 10.0)), 1.0, key="us_min_roe"
        )

        r5, r6, r7, r8 = st.columns(4)
        cfg["max_payout_ratio"] = r5.number_input(
            "最高派息率 (%)", 30.0, 150.0, float(cfg.get("max_payout_ratio", 90.0)), 5.0, key="us_max_po"
        )
        cfg["max_debt_to_equity"] = r6.number_input(
            "最高 D/E (% 金融/REITs豁免)", 20.0, 500.0, float(cfg.get("max_debt_to_equity", 200.0)), 10.0, key="us_max_dte"
        )
        cfg["max_pe_ttm"] = r7.number_input(
            "最高 PE (TTM)", 5.0, 100.0, float(cfg.get("max_pe_ttm", 35.0)), 1.0, key="us_max_pe"
        )
        cfg["max_volatility"] = r8.number_input(
            "最高年化波动率 (%)", 10.0, 100.0, float(cfg.get("max_volatility", 40.0)), 2.5, key="us_max_vol"
        )

        b1, b2 = st.columns(2)
        if b1.button("💾 保存美股规则", key="us_save_cfg", width="stretch"):
            settings_dao.save_screener_config("US", cfg)
            st.success("美股筛选规则已保存！")
        if b2.button("↩️ 恢复美股默认", key="us_reset_cfg", width="stretch"):
            settings_dao.save_screener_config("US", config.DEFAULT_SCREENER_CONFIG["US"])
            st.rerun()

    target_symbols = us_client.get_pool_symbols(selected_pool)
    if inc_sync or force_sync:
        prog_bar = st.progress(0.0, text="准备同步美股数据...")

        def _cb(idx: int, total: int, sym: str, msg: str) -> None:
            prog_bar.progress(min(0.99, idx / max(1, total)), text=msg)

        sync_res = us_client.sync_symbols(
            target_symbols,
            force_refresh=force_sync,
            progress_callback=_cb,
        )
        prog_bar.progress(1.0, text="美股数据同步完成！")
        st.success(
            f"美股同步完成：共 {sync_res['requested']} 只，"
            f"本次拉取 {sync_res['synced']} 只，"
            f"缓存命中跳过 {sync_res['cached_skipped']} 只"
            + (f"，失败 {len(sync_res['errors'])} 只" if sync_res["errors"] else "")
        )

    cached_quotes = market_dao.get_market_quotes("US", target_symbols)
    if cached_quotes.empty:
        st.info("本地暂无美股缓存数据，请点击上方「🔄 增量更新美股」拉取行情与历史分红。")
        return

    res = screener.screen("US", target_symbols, screener_config=cfg, weights=weights)
    _render_screener_results("US", res, screener, portfolio_dao)


def _render_screener_results(
    market: str,
    res: Any,
    screener: DividendScreener,
    portfolio_dao: PortfolioDAO,
) -> None:
    s = res.summary
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("扫描标的数", f"{s['total_scanned']} 只")
    k2.metric("通过筛选数", f"{s['passed_count']} 只")
    k3.metric("入选平均股息率", f"{s['avg_yield']:.2f}%")
    k4.metric("入选平均波动率", f"{s['avg_volatility']:.2f}%")

    show_all = st.checkbox("显示全部扫描标的（含未通过及淘汰原因）", value=False, key=f"{market}_show_all")
    display_df = res.all_df if show_all else res.passed_df

    if display_df.empty:
        st.warning("当前条件下暂无符合要求的标的，可适当放宽上方筛选规则或切换到显示全部查看淘汰原因。")
        return

    # Scatter plot: Volatility vs Dividend Yield
    plot_df = display_df.dropna(subset=["dividend_yield_ttm"]).copy()
    if not plot_df.empty:
        plot_df["vol_plot"] = plot_df["annual_volatility"].fillna(25.0)
        plot_df["mv_size"] = plot_df["market_cap_display"].fillna(50.0).clip(lower=10.0)
        if market == "US" and "cn_name" in plot_df.columns:
            plot_df["display_title"] = plot_df.apply(
                lambda r: f"{r['cn_name']} ({r['name']})" if r["cn_name"] != "—" else str(r["name"]),
                axis=1,
            )
            hover_col = "display_title"
        else:
            hover_col = "name"
        fig = px.scatter(
            plot_df,
            x="vol_plot",
            y="dividend_yield_ttm",
            size="mv_size",
            color="total_score",
            hover_name=hover_col,
            hover_data=["symbol", "pe_ttm", "roe", "consecutive_div_years", "rating"],
            color_continuous_scale="Tealgrn",
            labels={
                "vol_plot": "年化波动率 (%)",
                "dividend_yield_ttm": "股息率 TTM (%)",
                "total_score": "综合得分",
            },
            title=f"{'A股' if market == 'CN' else '美股'}红利低波风险收益分布（越靠左上角越具高息低波特征）",
        )
        fig.update_layout(height=380, margin=dict(l=20, r=20, t=45, b=20))
        st.plotly_chart(fig, width="stretch")

    mv_col_label = "总市值(亿¥)" if market == "CN" else "市值(B$)"
    if market == "US":
        cols = [
            "symbol",
            "cn_name",
            "name",
            "sector_cn",
            "close_price",
            "dividend_yield_ttm",
            "consecutive_div_years",
            "div_cagr_3y",
            "roe",
            "payout_ratio",
            "pe_ttm",
            "pb",
            "annual_volatility",
            "market_cap_display",
            "total_score",
            "rating",
            "warning_flags",
        ]
    else:
        cols = [
            "symbol",
            "name",
            "industry",
            "close_price",
            "dividend_yield_ttm",
            "consecutive_div_years",
            "div_cagr_3y",
            "roe",
            "payout_ratio",
            "pe_ttm",
            "pb",
            "annual_volatility",
            "market_cap_display",
            "total_score",
            "rating",
            "warning_flags",
        ]
    if show_all:
        cols.extend(["passed", "reject_reasons"])

    table_df = display_df[[c for c in cols if c in display_df.columns]].rename(
        columns={
            "symbol": "代码",
            "cn_name": "中文名称",
            "name": "英文名称" if market == "US" else "名称",
            "industry": "行业",
            "sector_cn": "板块",
            "sector": "板块",
            "close_price": "最新价",
            "dividend_yield_ttm": "股息率(%)",
            "consecutive_div_years": "连续分红(年)",
            "div_cagr_3y": "3年股息CAGR(%)",
            "roe": "ROE(%)",
            "payout_ratio": "派息率(%)",
            "pe_ttm": "PE(TTM)",
            "pb": "PB",
            "annual_volatility": "波动率(%)",
            "market_cap_display": mv_col_label,
            "total_score": "综合得分",
            "rating": "评级",
            "warning_flags": "风险提示",
            "passed": "是否通过",
            "reject_reasons": "未通过原因",
        }
    )
    st.dataframe(table_df, width="stretch", hide_index=True, height=400)

    # Stock Inspector + 1-Click Add to Portfolio
    st.markdown("---")
    st.subheader("🔍 个股深度透视与一键建仓")
    options = display_df["symbol"].tolist()
    name_map = dict(zip(display_df["symbol"], display_df["name"]))
    cn_name_map = dict(zip(display_df["symbol"], display_df.get("cn_name", display_df["name"])))

    def _fmt_option(sym: str) -> str:
        en = name_map.get(sym, sym)
        cn = cn_name_map.get(sym, "—")
        if market == "US" and cn and cn != "—":
            return f"{sym} - {cn} ({en})"
        return f"{sym} - {en}"

    selected_sym = st.selectbox(
        "选择标的查看五维雷达图、历史分红曲线及快速建仓",
        options=options,
        format_func=_fmt_option,
        key=f"{market}_inspect_sym",
    )

    if selected_sym:
        row_data = display_df[display_df["symbol"] == selected_sym].iloc[0]
        detail = screener.get_stock_detail(market, selected_sym)
        display_label = (
            f"{row_data['cn_name']} ({row_data['name']})"
            if market == "US" and row_data.get("cn_name") and row_data.get("cn_name") != "—"
            else str(row_data["name"])
        )

        c_left, c_right = st.columns([1, 1.3])
        with c_left:
            categories = ["股息率", "分红持续性", "ROE与盈利", "安全垫/现金流", "低估值与低波"]
            values = [
                float(row_data["score_yield"]),
                float(row_data["score_stability"]),
                float(row_data["score_quality"]),
                float(row_data["score_safety"]),
                float(row_data["score_val_vol"]),
            ]
            radar = go.Figure(
                data=go.Scatterpolar(
                    r=values + [values[0]],
                    theta=categories + [categories[0]],
                    fill="toself",
                    name=selected_sym,
                    line_color="#0F766E",
                )
            )
            radar.update_layout(
                polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
                showlegend=False,
                height=320,
                margin=dict(l=35, r=35, t=40, b=25),
                title=f"{display_label} 综合得分 {row_data['total_score']} ({row_data['rating']}级)",
            )
            st.plotly_chart(radar, width="stretch")

        with c_right:
            ann_div = detail["dividends_annual"]
            if not ann_div.empty:
                bar = px.bar(
                    ann_div.tail(10),
                    x="fiscal_year",
                    y="cash_div_pre_tax",
                    labels={"fiscal_year": "分红年度", "cash_div_pre_tax": "每股税前分红"},
                    title=f"{display_label} 历年每股现金分红趋势",
                    color_discrete_sequence=["#0284C7"],
                )
                bar.update_layout(height=320, margin=dict(l=20, r=20, t=40, b=20))
                st.plotly_chart(bar, width="stretch")
            else:
                st.info("暂无历年分红柱状图数据。")

        with st.container(border=True):
            st.markdown(f"**一键将 `{selected_sym} ({display_label})` 加入我的持仓**")
            f1, f2, f3, f4 = st.columns(4)
            q_shares = f1.number_input(
                "持有股数",
                min_value=1.0,
                value=1000.0 if market == "CN" else 50.0,
                step=100.0 if market == "CN" else 10.0,
                key=f"{market}_q_shares_{selected_sym}",
            )
            default_price = float(row_data["close_price"]) if pd.notna(row_data["close_price"]) else 10.0
            q_cost = f2.number_input(
                "买入均价",
                min_value=0.01,
                value=max(0.01, default_price),
                step=0.1,
                key=f"{market}_q_cost_{selected_sym}",
            )
            q_date = f3.date_input(
                "建仓日期",
                value=date.today(),
                key=f"{market}_q_date_{selected_sym}",
            )
            q_acct = f4.text_input(
                "账户标签",
                value="A股红利仓" if market == "CN" else "美股红利仓",
                key=f"{market}_q_acct_{selected_sym}",
            )

            total_cost_native = float(q_shares) * float(q_cost)
            ttm_dps = float(row_data["ttm_dps"]) if pd.notna(row_data.get("ttm_dps")) else 0.0
            est_div_native = float(q_shares) * ttm_dps
            ccy_sym = "¥" if market == "CN" else "$"

            if market == "CN":
                preview_msg = (
                    f"💰 预计买入总金额：**¥{total_cost_native:,.2f}**"
                    f"（约 **{total_cost_native / 10000.0:.2f} 万元**）"
                )
            else:
                fx_rec = screener.dao.get_fx_rate("USD/CNY")
                fx_rate = float(fx_rec["rate"]) if fx_rec else config.DEFAULT_USD_CNY_FALLBACK
                total_cost_cny = total_cost_native * fx_rate
                preview_msg = (
                    f"💰 预计买入总金额：**${total_cost_native:,.2f}**"
                    f"（按汇率 {fx_rate:.4f} 折合 **¥{total_cost_cny:,.2f}**，即 **{total_cost_cny / 10000.0:.2f} 万元**）"
                )

            if est_div_native > 0:
                preview_msg += f" ｜ 按当前 TTM 分红估算年税前分红：**{ccy_sym}{est_div_native:,.2f}**"

            st.info(preview_msg)
            if st.button("✅ 加入我的持仓", type="primary", key=f"{market}_quick_add_btn_{selected_sym}"):
                saved_name = (
                    str(row_data["cn_name"])
                    if market == "US" and row_data.get("cn_name") and row_data.get("cn_name") != "—"
                    else str(row_data["name"])
                )
                portfolio_dao.add_holding(
                    market=market,
                    symbol=selected_sym,
                    name=saved_name,
                    shares=float(q_shares),
                    avg_cost=float(q_cost),
                    buy_date=q_date.strftime("%Y-%m-%d"),
                    account_name=q_acct,
                    asset_category="CN_DIVIDEND" if market == "CN" else "US_DIVIDEND",
                )
                st.success(f"已成功将 {selected_sym} ({display_label}) 加入持仓！")


def _render_us_growth_track_a(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    growth_screener: USGrowthScreener,
    us_client: USYFinanceClient,
) -> None:
    cfg = settings_dao.get_us_growth_config()
    target_symbols = us_client.get_growth_pool_symbols()

    c_info, c_inc, c_force = st.columns([2.2, 1.3, 1.3])
    with c_info:
        st.markdown(f"**内置护城河成长池 + 自定义标的**：共 `{len(target_symbols)}` 只（含 `BRK-B` 等，不要求股息率）")
    with c_inc:
        inc_sync = st.button("🔄 增量更新成长股", key="usg_inc_sync", width="stretch", type="primary")
    with c_force:
        force_sync = st.button("⚡ 强制刷新缓存", key="usg_force_sync", width="stretch")

    with st.expander("➕ 手动添加美股成长 Ticker", expanded=False):
        a1, a2 = st.columns([2, 1])
        with a1:
            new_sym = st.text_input("输入美股代码（如 TSLA, AMD, CRM, BRK-B）", key="usg_custom_input")
        with a2:
            st.write("")
            st.write("")
            if st.button("添加并同步", key="usg_add_custom_btn", width="stretch"):
                s = new_sym.upper().strip()
                if s:
                    settings_dao.add_custom_ticker("US_GROWTH", s)
                    with st.spinner(f"正在拉取 {s} 5年行情与财报..."):
                        try:
                            us_client.sync_single_stock(s, force_refresh=True)
                            st.success(f"已添加并同步 {s}")
                        except Exception as exc:
                            st.error(f"同步失败: {exc}")
                    st.rerun()

        custom_list = settings_dao.get_custom_tickers("US_GROWTH")
        if custom_list:
            st.caption(f"当前自定义成长标的：{', '.join(custom_list)}")
            rem = st.selectbox("移除自定义成长标的", ["(不移除)"] + custom_list, key="usg_rem_sel")
            if rem != "(不移除)" and st.button("确认移除", key="usg_rem_btn"):
                settings_dao.remove_custom_ticker("US_GROWTH", rem)
                st.rerun()

    with st.expander("⚙️ 优质成长筛选底线与金融巨头特判配置", expanded=False):
        r1, r2, r3, r4 = st.columns(4)
        cfg["min_roe"] = r1.number_input(
            "最低 ROE / ROIC (%)", 0.0, 50.0, float(cfg.get("min_roe", 15.0)), 1.0, key="usg_min_roe"
        )
        cfg["min_growth_cagr"] = r2.slider(
            "最低营收或FCF增速 (%)", 0.0, 25.0, float(cfg.get("min_growth_cagr", 8.0)), 1.0, key="usg_min_g"
        )
        cfg["max_pe_ttm"] = r3.number_input(
            "最高 PE (TTM)", 10.0, 120.0, float(cfg.get("max_pe_ttm", 35.0)), 1.0, key="usg_max_pe"
        )
        cfg["max_peg"] = r4.number_input(
            "最高 PEG", 0.5, 5.0, float(cfg.get("max_peg", 2.0)), 0.1, key="usg_max_peg"
        )

        val_modes = {
            "pe_or_peg": "PE 或 PEG 满足其一即可（推荐）",
            "pe_only": "仅按 PE 上限过滤",
            "peg_only": "仅按 PEG 上限过滤",
            "both": "PE 与 PEG 须同时满足",
        }
        r5, r6, r7, r8 = st.columns(4)
        cur_vm = cfg.get("valuation_mode", "pe_or_peg")
        cfg["valuation_mode"] = r5.selectbox(
            "估值安全边际模式",
            options=list(val_modes.keys()),
            index=list(val_modes.keys()).index(cur_vm if cur_vm in val_modes else "pe_or_peg"),
            format_func=lambda k: val_modes[k],
            key="usg_val_mode",
        )
        cfg["max_debt_to_equity"] = r6.number_input(
            "最高 D/E (% 非金融)", 20.0, 400.0, float(cfg.get("max_debt_to_equity", 150.0)), 10.0, key="usg_max_dte"
        )
        cfg["max_volatility"] = r7.number_input(
            "最高年化波动率 (%)", 15.0, 100.0, float(cfg.get("max_volatility", 40.0)), 2.5, key="usg_max_vol"
        )
        cfg["max_drawdown"] = r8.number_input(
            "最高最大回撤 (%)", 15.0, 80.0, float(cfg.get("max_drawdown", 35.0)), 2.5, key="usg_max_mdd"
        )

        f1, f2, f3, f4 = st.columns(4)
        cfg["min_market_cap_billion"] = f1.number_input(
            "最低总市值 (B$)", 1.0, 500.0, float(cfg.get("min_market_cap_billion", 20.0)), 5.0, key="usg_min_mv"
        )
        cfg["require_positive_fcf"] = f2.checkbox(
            "要求自由现金流 FCF > 0", value=bool(cfg.get("require_positive_fcf", True)), key="usg_pos_fcf"
        )
        cfg["financial_giant_exemption"] = f3.checkbox(
            "🛡️ 金融/控股巨头特判开关 (保护BRK-B)",
            value=bool(cfg.get("financial_giant_exemption", True)),
            key="usg_fin_exempt",
        )
        cfg["financial_max_pb"] = f4.number_input(
            "金融特判最高 PB", 0.5, 5.0, float(cfg.get("financial_max_pb", 1.8)), 0.1, key="usg_fin_pb"
        )

        b1, b2 = st.columns(2)
        if b1.button("💾 保存成长选股规则", key="usg_save_cfg", width="stretch"):
            settings_dao.save_us_growth_config(cfg)
            st.success("美股优质成长筛选规则已保存！")
        if b2.button("↩️ 恢复成长默认规则", key="usg_reset_cfg", width="stretch"):
            settings_dao.save_us_growth_config(config.DEFAULT_US_GROWTH_CONFIG)
            st.rerun()

    if inc_sync or force_sync:
        prog_bar = st.progress(0.0, text="准备同步美股优质成长数据...")

        def _cb(idx: int, total: int, sym: str, msg: str) -> None:
            prog_bar.progress(min(0.99, idx / max(1, total)), text=msg)

        sync_res = us_client.sync_extended_symbols(
            target_symbols,
            force_refresh=force_sync,
            progress_callback=_cb,
        )
        prog_bar.progress(1.0, text="美股成长数据同步完成！")
        st.success(
            f"同步完成：共 {sync_res['requested']} 只，"
            f"本次拉取 {sync_res['synced']} 只，"
            f"缓存命中跳过 {sync_res['cached_skipped']} 只"
            + (f"，失败 {len(sync_res['errors'])} 只" if sync_res["errors"] else "")
        )

    q_df = market_dao.get_market_quotes("US", target_symbols)
    if q_df.empty:
        st.info("本地暂无美股成长池缓存数据，请点击上方「🔄 增量更新成长股」首次拉取 5 年行情与财务数据。")
        return

    res = growth_screener.screen_quality_growth(target_symbols, growth_config=cfg)
    s = res.summary
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("扫描标的数", f"{s['total_scanned']} 只")
    k2.metric("通过筛选数", f"{s['passed_count']} 只")
    k3.metric("入选平均 ROE", f"{s['avg_roe']:.1f}%")
    k4.metric("入选平均质量分", f"{s['avg_score']:.1f} 分")

    show_all = st.checkbox("显示全部扫描标的（含未通过及淘汰原因）", value=False, key="usg_show_all")
    display_df = res.all_df if show_all else res.passed_df

    if display_df.empty:
        st.warning("当前条件下暂无通过的成长股，可勾选「显示全部」查看淘汰原因或适度放宽规则。")
        return

    plot_df = display_df.dropna(subset=["total_score"]).copy()
    if not plot_df.empty:
        plot_df["x_vol"] = plot_df["annual_volatility"].fillna(25.0)
        plot_df["mv_size"] = plot_df["market_cap_b"].fillna(50.0).clip(lower=10.0)
        plot_df["hover_title"] = plot_df.apply(
            lambda r: f"{r['cn_name']} ({r['name']})" if r["cn_name"] != "—" else str(r["name"]),
            axis=1,
        )
        fig = px.scatter(
            plot_df,
            x="x_vol",
            y="total_score",
            size="mv_size",
            color="shareholder_yield",
            hover_name="hover_title",
            hover_data=["symbol", "roe", "revenue_cagr", "pe_ttm", "peg_ratio", "rating"],
            color_continuous_scale="Tealgrn",
            labels={
                "x_vol": "年化波动率 (%)",
                "total_score": "综合质量分 (0~100)",
                "shareholder_yield": "股东总收益率(%)",
            },
            title="美股优质成长：抗跌性 vs 综合质量分分布（越靠左上角代表质量越高且越稳健）",
        )
        fig.update_layout(height=360, margin=dict(l=20, r=20, t=45, b=20))
        st.plotly_chart(fig, width="stretch")

    # Format display table with clean N/A fallbacks
    tbl = pd.DataFrame(
        {
            "代码": display_df["symbol"],
            "中文名称": display_df["cn_name"],
            "英文名称": display_df["name"],
            "行业": display_df["sector_cn"],
            "最新价($)": display_df["close_price"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "综合质量分": display_df["total_score"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "评级": display_df["rating"],
            "ROE(%)": display_df["roe"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "ROIC(%)": display_df["roic"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "营收CAGR(%)": display_df["revenue_cagr"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "FCF CAGR(%)": display_df["fcf_cagr"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "TTM股息率(%)": display_df["dividend_yield_ttm"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "净回购率(%)": display_df["buyback_yield"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "股东总收益率(%)": display_df["shareholder_yield"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "PE(TTM)": display_df["pe_ttm"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "PEG": display_df["peg_ratio"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "1年最大回撤(%)": display_df["max_drawdown_1y"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "波动率(%)": display_df["annual_volatility"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
        }
    )
    if show_all:
        tbl["是否通过"] = display_df["passed"]
        tbl["淘汰原因"] = display_df["reject_reasons"]
    st.dataframe(tbl, width="stretch", hide_index=True, height=400)

    # Inspector & Quick Add
    st.markdown("---")
    st.subheader("🔍 成长个股质量雷达与一键建仓")
    opts = display_df["symbol"].tolist()
    row_lookup = {r["symbol"]: r for _, r in display_df.iterrows()}

    def _fmt_g(s_code: str) -> str:
        r = row_lookup[s_code]
        return f"{s_code} - {r['cn_name']} ({r['name']})" if r["cn_name"] != "—" else f"{s_code} - {r['name']}"

    sel_sym = st.selectbox("选择成长股查看五维质量雷达及一键建仓", opts, format_func=_fmt_g, key="usg_inspect_sym")
    if sel_sym:
        rd = row_lookup[sel_sym]
        disp_lbl = f"{rd['cn_name']} ({rd['name']})" if rd["cn_name"] != "—" else str(rd["name"])
        save_nm = str(rd["cn_name"]) if rd["cn_name"] != "—" else str(rd["name"])

        col_r1, col_r2 = st.columns([1, 1.2])
        with col_r1:
            cats = ["护城河ROE/ROIC", "内生增速", "股东总收益", "估值安全边际", "低波抗回撤"]
            vals = [
                float(rd["score_moat"]) if pd.notna(rd["score_moat"]) else 50.0,
                float(rd["score_growth"]) if pd.notna(rd["score_growth"]) else 50.0,
                float(rd["score_shareholder_yield"]) if pd.notna(rd["score_shareholder_yield"]) else 50.0,
                float(rd["score_valuation"]) if pd.notna(rd["score_valuation"]) else 50.0,
                float(rd["score_defense"]) if pd.notna(rd["score_defense"]) else 50.0,
            ]
            radar = go.Figure(
                data=go.Scatterpolar(
                    r=vals + [vals[0]],
                    theta=cats + [cats[0]],
                    fill="toself",
                    name=sel_sym,
                    line_color="#0284C7",
                )
            )
            radar.update_layout(
                polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
                showlegend=False,
                height=310,
                margin=dict(l=35, r=35, t=40, b=20),
                title=f"{disp_lbl} 质量分 {rd['total_score']} ({rd['rating']}级)",
            )
            st.plotly_chart(radar, width="stretch")

        with col_r2:
            st.markdown(f"**{disp_lbl} 核心指标快照**")
            m1, m2, m3 = st.columns(3)
            m1.metric("股东总收益率", f"{_fmt_num_or_na(rd['shareholder_yield'])}%", f"股息 {_fmt_num_or_na(rd['dividend_yield_ttm'])}% + 回购 {_fmt_num_or_na(rd['buyback_yield'])}%")
            m2.metric("ROE / ROIC", f"{_fmt_num_or_na(rd['roe'], '{:.1f}')}%", f"ROIC {_fmt_num_or_na(rd['roic'], '{:.1f}')}%")
            m3.metric("PE / PEG / PB", f"{_fmt_num_or_na(rd['pe_ttm'], '{:.1f}')}", f"PEG {_fmt_num_or_na(rd['peg_ratio'])} | PB {_fmt_num_or_na(rd['pb'])}")
            if rd.get("warning_flags"):
                st.caption(f"ℹ️ 备注/提示：{rd['warning_flags']}")
            if rd.get("reject_reasons"):
                st.warning(f"未通过原因：{rd['reject_reasons']}")

        px_val = float(rd["close_price"]) if pd.notna(rd["close_price"]) else 100.0
        dps_val = px_val * (float(rd["dividend_yield_ttm"]) / 100.0) if pd.notna(rd["dividend_yield_ttm"]) else 0.0
        _render_us_quick_add_box(
            market_dao=market_dao,
            portfolio_dao=portfolio_dao,
            sym=sel_sym,
            display_label=disp_lbl,
            save_name=save_nm,
            default_price=px_val,
            ttm_dps=dps_val,
            key_prefix="usg_qa",
            asset_category="US_GROWTH",
            default_acct="美股优质成长仓",
        )


def _render_us_growth_track_b(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    growth_screener: USGrowthScreener,
    us_client: USYFinanceClient,
) -> None:
    target_etfs = us_client.get_etf_pool_symbols()

    e1, e2, e3 = st.columns([2.2, 1.3, 1.3])
    with e1:
        st.markdown(f"**核心宽基与成长 ETF 池**：共 `{len(target_etfs)}` 只（不设淘汰线，全部横向对比择时）")
    with e2:
        inc_sync = st.button("🔄 增量更新 ETF", key="usetf_inc_sync", width="stretch", type="primary")
    with e3:
        force_sync = st.button("⚡ 强制刷新 ETF", key="usetf_force_sync", width="stretch")

    with st.expander("➕ 手动添加美股 ETF Ticker", expanded=False):
        a1, a2 = st.columns([2, 1])
        with a1:
            new_etf = st.text_input("输入美股 ETF 代码（如 QQQM, VTI, XLK, SOXX）", key="usetf_custom_input")
        with a2:
            st.write("")
            st.write("")
            if st.button("添加并同步", key="usetf_add_btn", width="stretch"):
                s = new_etf.upper().strip()
                if s:
                    settings_dao.add_custom_ticker("US_ETF", s)
                    with st.spinner(f"正在拉取 {s} 5年收益与风险指标..."):
                        try:
                            us_client.sync_single_stock(s, force_refresh=True)
                            st.success(f"已添加并同步 {s}")
                        except Exception as exc:
                            st.error(f"同步失败: {exc}")
                    st.rerun()

        custom_etfs = settings_dao.get_custom_tickers("US_ETF")
        if custom_etfs:
            st.caption(f"当前自定义 ETF：{', '.join(custom_etfs)}")
            rem = st.selectbox("移除自定义 ETF", ["(不移除)"] + custom_etfs, key="usetf_rem_sel")
            if rem != "(不移除)" and st.button("确认移除", key="usetf_rem_btn"):
                settings_dao.remove_custom_ticker("US_ETF", rem)
                st.rerun()

    if inc_sync or force_sync:
        prog_bar = st.progress(0.0, text="准备同步美股核心 ETF 数据...")

        def _cb(idx: int, total: int, sym: str, msg: str) -> None:
            prog_bar.progress(min(0.99, idx / max(1, total)), text=msg)

        sync_res = us_client.sync_extended_symbols(
            target_etfs,
            force_refresh=force_sync,
            progress_callback=_cb,
        )
        prog_bar.progress(1.0, text="ETF 数据同步完成！")
        st.success(
            f"ETF 同步完成：共 {sync_res['requested']} 只，"
            f"本次拉取 {sync_res['synced']} 只，"
            f"缓存命中跳过 {sync_res['cached_skipped']} 只"
            + (f"，失败 {len(sync_res['errors'])} 只" if sync_res["errors"] else "")
        )

    res = growth_screener.compare_core_etfs(target_etfs)
    if res.df.empty:
        st.info("本地暂无核心 ETF 缓存数据，请点击上方「🔄 增量更新 ETF」拉取近 5 年业绩与分位数。")
        return

    s = res.summary
    k1, k2, k3 = st.columns(3)
    k1.metric("已缓存 ETF 数量", f"{s['count']} 只")
    k2.metric("平均近 3 年年化收益", f"{s['avg_3y_cagr']:.2f}%")
    k3.metric("平均 3 年夏普比率", f"{s['avg_sharpe']:.2f}")

    df = res.df
    c_left, c_right = st.columns(2)
    with c_left:
        p_df = df.dropna(subset=["return_3y_cagr", "max_drawdown_3y"]).copy()
        if not p_df.empty:
            p_df["hover_lbl"] = p_df.apply(
                lambda r: f"{r['symbol']} {r['cn_name']}" if r["cn_name"] != "—" else r["symbol"],
                axis=1,
            )
            fig_etf = px.scatter(
                p_df,
                x="max_drawdown_3y",
                y="return_3y_cagr",
                color="sharpe_ratio_3y",
                text="symbol",
                hover_name="hover_lbl",
                color_continuous_scale="Tealgrn",
                labels={
                    "max_drawdown_3y": "近3年最大回撤 (%)",
                    "return_3y_cagr": "近3年年化收益率 (%)",
                    "sharpe_ratio_3y": "夏普比率",
                },
                title="核心 ETF 收益与回撤对比（越靠左上角性价比越高）",
            )
            fig_etf.update_traces(textposition="top center")
            fig_etf.update_layout(height=340, margin=dict(l=20, r=20, t=45, b=20))
            st.plotly_chart(fig_etf, width="stretch")

    with c_right:
        pct_df = df.dropna(subset=["price_percentile_3y"]).sort_values("price_percentile_3y", ascending=True)
        if not pct_df.empty:
            fig_pct = px.bar(
                pct_df,
                x="price_percentile_3y",
                y="symbol",
                orientation="h",
                color="price_percentile_3y",
                color_continuous_scale="RdYlGn_r",
                range_x=[0, 105],
                labels={"price_percentile_3y": "近3年价格区间分位数 (%)", "symbol": "ETF代码"},
                title="当前价格处于近3年历史分位数（低分位适合加大定投）",
            )
            fig_pct.add_vline(x=30, line_dash="dash", line_color="#0F766E")
            fig_pct.add_vline(x=75, line_dash="dash", line_color="#DC2626")
            fig_pct.update_layout(height=340, margin=dict(l=20, r=20, t=45, b=20))
            st.plotly_chart(fig_pct, width="stretch")

    tbl = pd.DataFrame(
        {
            "代码": df["symbol"],
            "中文名称": df["cn_name"],
            "英文名称": df["name"],
            "最新价($)": df["close_price"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "管理费率(%)": df["expense_ratio"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "TTM股息率(%)": df["dividend_yield_ttm"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "近1年年化(%)": df["return_1y_cagr"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "近3年年化(%)": df["return_3y_cagr"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "近5年年化(%)": df["return_5y_cagr"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "3年夏普比率": df["sharpe_ratio_3y"].apply(lambda v: _fmt_num_or_na(v, "{:.2f}")),
            "3年最大回撤(%)": df["max_drawdown_3y"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "组合平均PE": df["pe_ttm"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "3年价格分位(%)": df["price_percentile_3y"].apply(lambda v: _fmt_num_or_na(v, "{:.1f}")),
            "当前位置": df["valuation_zone"],
        }
    )
    st.dataframe(tbl, width="stretch", hide_index=True, height=360)

    # Quick Add ETF to Portfolio
    st.markdown("---")
    etf_opts = df["symbol"].tolist()
    etf_lookup = {r["symbol"]: r for _, r in df.iterrows()}

    def _fmt_etf(s_code: str) -> str:
        r = etf_lookup[s_code]
        return f"{s_code} - {r['cn_name']}" if r["cn_name"] != "—" else f"{s_code} - {r['name']}"

    sel_etf = st.selectbox("选择核心 ETF 快速加入持仓", etf_opts, format_func=_fmt_etf, key="usetf_quick_sel")
    if sel_etf:
        er = etf_lookup[sel_etf]
        d_lbl = f"{er['cn_name']} ({er['name']})" if er["cn_name"] != "—" else str(er["name"])
        s_nm = str(er["cn_name"]) if er["cn_name"] != "—" else str(er["name"])
        px_v = float(er["close_price"]) if pd.notna(er["close_price"]) else 100.0
        dps_v = px_v * (float(er["dividend_yield_ttm"]) / 100.0) if pd.notna(er["dividend_yield_ttm"]) else 0.0
        _render_us_quick_add_box(
            market_dao=market_dao,
            portfolio_dao=portfolio_dao,
            sym=sel_etf,
            display_label=d_lbl,
            save_name=s_nm,
            default_price=px_v,
            ttm_dps=dps_v,
            key_prefix="usetf_qa",
            asset_category="US_GROWTH",
            default_acct="美股核心ETF仓",
        )


def _render_us_growth_tab(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    growth_screener: USGrowthScreener,
    us_client: USYFinanceClient,
) -> None:
    sub_a, sub_b = st.tabs(["🏰 轨道 A：美股优质护城河个股筛选", "📦 轨道 B：美股核心 ETF 横向对比池"])
    with sub_a:
        _render_us_growth_track_a(market_dao, portfolio_dao, settings_dao, growth_screener, us_client)
    with sub_b:
        _render_us_growth_track_b(market_dao, portfolio_dao, settings_dao, growth_screener, us_client)


def render_screener_page(
    market_dao: MarketDataDAO,
    portfolio_dao: PortfolioDAO,
    settings_dao: SettingsDAO,
    screener: DividendScreener,
    growth_screener: USGrowthScreener,
    ts_client: TushareClient | None,
    us_client: USYFinanceClient,
) -> None:
    """Render the multi-market long-term dividend & quality growth screener page."""
    st.title("🎯 长期红利与优质成长选股引擎 (A股 + 美股)")
    st.caption("覆盖「A股红利低波」「美股股息贵族」与「美股优质成长(护城河个股+核心ETF)」三引擎")

    tab_cn, tab_us, tab_us_growth = st.tabs(
        ["🇨🇳 A股红利低波选股", "🇺🇸 美股股息贵族选股", "🚀 US 美股优质成长选股"]
    )
    with tab_cn:
        _render_cn_screener_tab(market_dao, portfolio_dao, settings_dao, screener, ts_client)
    with tab_us:
        _render_us_screener_tab(market_dao, portfolio_dao, settings_dao, screener, us_client)
    with tab_us_growth:
        _render_us_growth_tab(market_dao, portfolio_dao, settings_dao, growth_screener, us_client)
