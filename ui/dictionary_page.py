"""Data Dictionary & Formula Reference page UI."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.data_dictionary import get_categories, search_metrics
from core.tax_engine import TaxEngine


def render_dictionary_page() -> None:
    """Render searchable financial indicator & formula reference dictionary."""
    st.title("📖 指标与公式数据字典")
    st.caption("覆盖选股规则参数、五维打分体系、红利税阶梯、YoC 与财务自由复利推演的全部口径与数学公式")

    c1, c2 = st.columns([2.2, 1.3])
    with c1:
        query = st.text_input(
            "🔍 搜索指标名称、英文代码或关键字",
            placeholder="例如：ROE、派息率、波动率、FCF、YoC、红利税...",
            key="dict_search_query",
        )
    with c2:
        categories = ["全部分类"] + get_categories()
        selected_cat = st.selectbox("按模块分类筛选", options=categories, key="dict_cat_select")

    metrics = search_metrics(query=query, category=selected_cat)
    st.caption(f"共匹配到 **{len(metrics)}** 项指标与公式说明")

    if not metrics:
        st.info("未找到匹配的指标，请尝试清空关键词或切换分类。")
        return

    tab_cards, tab_table = st.tabs(["📚 指标精讲与公式卡片", "📋 全部指标速查总表"])

    with tab_cards:
        current_cat = ""
        for item in metrics:
            if item.category != current_cat:
                current_cat = item.category
                st.subheader(current_cat)

            with st.container(border=True):
                h_col1, h_col2 = st.columns([3, 1])
                h_col1.markdown(f"#### {item.name}")
                h_col2.caption(f"字段标识：`{item.key}`")

                st.write(item.plain_meaning)
                st.latex(item.formula_latex)

                m1, m2 = st.columns(2)
                with m1:
                    st.markdown(f"**📊 数据来源**：{item.data_source}")
                    st.markdown(f"**⚙️ 系统默认门槛**：{item.default_rule}")
                with m2:
                    st.markdown(f"**🎯 推荐配置范围**：{item.recommended_range}")
                    st.markdown(f"**⚠️ 避坑提示**：{item.pitfall_note}")

    with tab_table:
        df = pd.DataFrame(
            [
                {
                    "分类": m.category,
                    "指标名称": m.name,
                    "简明公式": m.formula_summary,
                    "系统默认规则": m.default_rule,
                    "推荐参考范围": m.recommended_range,
                }
                for m in metrics
            ]
        )
        st.dataframe(df, width="stretch", hide_index=True, height=520)

    # Interactive Formula Sandbox (uses core.tax_engine directly)
    st.markdown("---")
    with st.expander("🧮 常用红利公式实时验算器（输入数字立刻看结果）", expanded=False):
        s1, s2, s3, s4, s5 = st.columns(5)
        calc_market = s1.selectbox("市场", ["CN", "US"], format_func=lambda x: "A股 (CN)" if x == "CN" else "美股 (US)", key="dict_calc_mkt")
        calc_price = s2.number_input("当前股价", min_value=0.01, value=30.30, step=0.5, key="dict_calc_price")
        calc_cost = s3.number_input("买入成本价", min_value=0.01, value=24.50, step=0.5, key="dict_calc_cost")
        calc_dps = s4.number_input("每股年税前分红", min_value=0.0, value=0.94, step=0.05, key="dict_calc_dps")
        calc_shares = s5.number_input("持有股数", min_value=1.0, value=3000.0, step=100.0, key="dict_calc_shares")

        if calc_market == "CN":
            calc_days = st.slider("已持有天数（决定A股红利税档位）", 0, 730, 120, key="dict_calc_days")
            us_rate = 0.10
        else:
            calc_days = 0
            us_rate = st.slider("美股预扣税率 (%)", 0, 35, 10, key="dict_calc_us_rate") / 100.0

        gross_annual = calc_shares * calc_dps
        tax_res = TaxEngine().calculate(
            market=calc_market,
            gross_amount=gross_annual,
            holding_days=calc_days,
            default_us_rate=us_rate,
        )
        cy_gross = (calc_dps / calc_price) * 100.0 if calc_price > 0 else 0.0
        cy_net = cy_gross * (1.0 - tax_res.tax_rate)
        yoc_net = ((calc_dps * (1.0 - tax_res.tax_rate)) / calc_cost) * 100.0 if calc_cost > 0 else 0.0

        r1, r2, r3, r4 = st.columns(4)
        r1.metric("适用红利税档位", tax_res.tax_tier_label, f"税额 {tax_res.tax_amount:,.2f}")
        r2.metric("税后现价股息率", f"{cy_net:.2f}%", f"税前 {cy_gross:.2f}%")
        r3.metric("税后成本股息率 (YoC)", f"{yoc_net:.2f}%", f"每份分红净额 {calc_dps * (1.0 - tax_res.tax_rate):.3f}")
        r4.metric("年度税后到手分红", f"{tax_res.net_amount:,.2f}", f"月均 {tax_res.net_amount / 12.0:,.2f}")
