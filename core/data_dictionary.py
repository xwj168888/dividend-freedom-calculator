"""Framework-agnostic Data Dictionary of financial metrics, screening rules, and formulas."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDoc:
    """Structured documentation entry for a metric, screener parameter, or formula."""

    key: str
    name: str
    category: str
    plain_meaning: str
    formula_latex: str
    formula_summary: str
    data_source: str
    default_rule: str
    recommended_range: str
    pitfall_note: str


CATEGORIES: tuple[str, ...] = (
    "1. 分红收益与持续性",
    "2. 盈利质量与财务安全",
    "3. 估值、低波动与行业过滤",
    "4. 五维综合打分与评级",
    "5. 持仓红利税、YoC与财务自由",
)


METRIC_DICTIONARY: list[MetricDoc] = [
    # ==== 1. 分红收益与持续性 ====
    MetricDoc(
        key="dividend_yield_ttm",
        name="股息率 TTM (%) / 最低股息率 TTM",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "按当前股价买入后，过去连续 12 个月（TTM）每股税前现金分红能带来的年化现金回报率。"
            "它是红利选股最核心的收益锚。"
        ),
        formula_latex=r"\text{Dividend Yield}_{TTM} = \frac{\sum \text{近12个月每股税前现金分红}}{\text{最新收盘价}} \times 100\%",
        formula_summary="近12个月每股现金分红 ÷ 最新收盘价 × 100%",
        data_source="A股优先读取 Tushare daily_basic.dv_ttm；美股直接汇总近365天真实分红 ÷ 最新收盘价",
        default_rule="A股 ≥ 3.5% ；美股 ≥ 2.0%",
        recommended_range="A股 3.5% ~ 5.5% ；美股 2.0% ~ 4.5%",
        pitfall_note="股价暴跌会让分母变小，导致“被动高股息”。务必结合连续分红年数与盈利增速判断。",
    ),
    MetricDoc(
        key="max_dividend_yield",
        name="股息率上限防陷阱 (%)",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "专门用来拦截“超高股息陷阱”的上限开关。极高股息率往往源自一次性清仓式特别分红、"
            "周期顶峰暴利或公司基本面恶化导致的股价腰斩，下一年分红大概率断崖下滑。"
        ),
        formula_latex=r"\text{有效区间：}\; \text{Min\_Yield} \le \text{Dividend Yield}_{TTM} \le \text{Max\_Yield}",
        formula_summary="Min_Yield ≤ 股息率 TTM ≤ Max_Yield",
        data_source="选股引擎基于 TTM 股息率自动拦截",
        default_rule="A股 ≤ 15.0% ；美股 ≤ 12.0%（超过 9.5% 触发提示标签）",
        recommended_range="A股 10% ~ 15% ；美股 8% ~ 12%",
        pitfall_note="切勿盲目把上限调得过高，否则周期股见顶或特别分红股会排在榜首误导配置。",
    ),
    MetricDoc(
        key="consecutive_div_years",
        name="最少连续分红年数",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "公司从最近一个已派息年度起，向历史回溯连续每年都有真金白银现金分红（div_proc='实施'）的年数。"
            "用于淘汰“今年突击分红、去年一毛不拔”的伪红利股。"
        ),
        formula_latex=r"\text{Consecutive Years} = \max\{k \mid \forall i \in [0, k-1],\; \text{DPS}_{Y_0 - i} > 0\}",
        formula_summary="从最近分红年份向前连续每年现金分红 > 0 的年数",
        data_source="A股 Tushare dividend(实施)；美股 yfinance dividends 历史序列",
        default_rule="A股 ≥ 3 年（可调至 5~10 年）；美股 ≥ 5 年",
        recommended_range="A股 5 ~ 10 年（优质蓝筹常见）；美股 10 ~ 25 年（股息贵族）",
        pitfall_note="若当年尚处分红预案或未到除息季，系统会自动从上一年起算，不会误杀尚未除息的好公司。",
    ),
    MetricDoc(
        key="div_cagr_3y",
        name="3年 / 5年股息复合增长率 (CAGR %)",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "衡量公司过去 3 年或 5 年每股分红的年均复合增长速度。正增长代表公司不仅能持续给钱，还能帮你跑赢通胀。"
        ),
        formula_latex=r"\text{Div CAGR}_n = \left[\left(\frac{\text{DPS}_{t}}{\text{DPS}_{t-n}}\right)^{\frac{1}{n}} - 1\right] \times 100\%",
        formula_summary="[(最近完整年度DPS ÷ n年前DPS)^(1/n) - 1] × 100%",
        data_source="按完整会计年度汇总历史分红后计算",
        default_rule="占五维「分红持续性」子分数的 30%（连续年数占 70%）",
        recommended_range="0% ~ 12%（稳健提升型红利最佳）",
        pitfall_note="若 n 年前基准分红极低，CAGR 会显得虚高，需结合近 10 年柱状图看趋势是否平滑。",
    ),
    MetricDoc(
        key="payout_ratio",
        name="派息率 / 分红率 (% 最低与最高门槛)",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "公司把当年赚到的净利润（每股收益 EPS）拿出多少比例来分红。"
            "设「最低派息率」防“铁公鸡”，设「最高派息率」防“打肿脸充胖子借钱分红”。"
        ),
        formula_latex=r"\text{Payout Ratio} = \frac{\text{每股现金分红 (DPS)}}{\text{每股收益 (EPS)}} \times 100\%",
        formula_summary="每股现金分红 (DPS) ÷ 每股收益 (EPS) × 100%",
        data_source="A股用最近完整年度分红÷年报EPS；美股取 yfinance payoutRatio（ETF自动豁免）",
        default_rule="A股 15% ~ 85% ；美股 10% ~ 90%（超过 80% 标黄警告）",
        recommended_range="健康黄金区间：30% ~ 70%",
        pitfall_note="美股 REITs（如 O）因账面折旧高导致 GAAP 净利润偏小，派息率常高于 100%，筛选 REITs 时需放宽此上限。",
    ),
    MetricDoc(
        key="warning_flags",
        name="高息陷阱风险提示标签",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "即使某只股票通过了基础筛选，若存在潜在财务隐忧，系统也会在排行榜最后一列自动打出中文预警标签，提醒人工复核。"
        ),
        formula_latex=r"\text{触发条件：}\; \text{DY}>9.5\% \;\lor\; \text{Payout}>80\% \;\lor\; \text{FCF覆盖}<0.7\times \;\lor\; \text{净利YoY}<-25\%",
        formula_summary="股息率>9.5% / 派息率>80% / FCF覆盖<0.7x / 净利下滑>25%",
        data_source="选股引擎自动规则扫描",
        default_rule="提示而不直接淘汰，供人工二次核查",
        recommended_range="首选无任何风险提示的 S / A 级标的",
        pitfall_note="看到“净利润大幅下滑”配“高股息”时，要核查下一年度分红预案是否缩水。",
    ),

    # ==== 2. 盈利质量与财务安全 ====
    MetricDoc(
        key="roe",
        name="净资产收益率 ROE (%) / 最低ROE",
        category="2. 盈利质量与财务安全",
        plain_meaning=(
            "股东投入的每一元净资产一年能赚回多少净利润，是衡量企业护城河与赚钱效率的黄金指标。"
        ),
        formula_latex=r"\text{ROE} = \frac{\text{归母净利润}}{\text{平均股东权益}} \times 100\%,\quad \text{ROE}_{3Y} = \frac{1}{3}\sum_{i=1}^{3}\text{ROE}_{\text{年报},i}",
        formula_summary="净利润 ÷ 净资产 × 100%（筛选优先参考近3年年报均值）",
        data_source="A股 Tushare fina_indicator；美股 yfinance returnOnEquity（ETF豁免）",
        default_rule="A股 ≥ 8.0% ；美股 ≥ 10.0%",
        recommended_range="优质红利底仓通常在 10% ~ 22%",
        pitfall_note="部分周期股单年 ROE 飙升不可持续，系统优先采用近 3 年年报均值来平抑周期波动。",
    ),
    MetricDoc(
        key="debt_to_assets",
        name="最高资产负债率 (% 金融豁免 · A股)",
        category="2. 盈利质量与财务安全",
        plain_meaning=(
            "总负债占总资产的比例，衡量企业杠杆高低与抗风险能力。负债过高会导致利润被利息吞噬，分红难以为继。"
        ),
        formula_latex=r"\text{Debt to Assets} = \frac{\text{总负债}}{\text{总资产}} \times 100\%",
        formula_summary="总负债 ÷ 总资产 × 100%",
        data_source="Tushare fina_indicator.debt_to_assets 或 balancesheet 计算",
        default_rule="A股 ≤ 75.0%（银行、保险、证券、多元金融自动豁免）",
        recommended_range="非金融制造业/公用事业建议 ≤ 65% ~ 75%",
        pitfall_note="银行吸收储户存款计入负债，负债率天然在 90% 左右，因此系统对金融行业做了科学豁免。",
    ),
    MetricDoc(
        key="debt_to_equity",
        name="最高产权比率 D/E (% 金融/REITs豁免 · 美股)",
        category="2. 盈利质量与财务安全",
        plain_meaning=(
            "美股常用的杠杆指标，反映有息负债与股东权益的比值，用来排除靠极高举债维持分红的美股公司。"
        ),
        formula_latex=r"\text{D/E} = \frac{\text{总负债 (Total Debt)}}{\text{股东权益 (Shareholders' Equity)}} \times 100\%",
        formula_summary="总负债 ÷ 股东权益 × 100%",
        data_source="yfinance info.debtToEquity",
        default_rule="美股 ≤ 200.0%（Financial Services 与 Real Estate 自动豁免）",
        recommended_range="非金融实体企业建议 ≤ 150% ~ 200%",
        pitfall_note="美股部分消费龙头因长期回购股票注销股本，导致净资产变小、D/E 偏高，可结合 FCF 综合判断。",
    ),
    MetricDoc(
        key="free_cashflow",
        name="自由现金流 (FCF > 0) & 现金流分红覆盖倍数",
        category="2. 盈利质量与财务安全",
        plain_meaning=(
            "企业在满足日常经营和维持性固定资产投资（如买设备、建厂房）之后，真正剩下可以自由支配拿来分红的真金白银。"
        ),
        formula_latex=r"\text{FCF} = \text{经营现金流净额} - |\text{资本开支}|,\quad \text{覆盖倍数} = \frac{\text{FCF}}{\text{总股本} \times \text{DPS}_{TTM}}",
        formula_summary="FCF = 经营现金流 - |资本开支| ；覆盖倍数 = FCF ÷ 预计年度总派息额",
        data_source="A股 Tushare cashflow 表自动兜底计算；美股 yfinance freeCashflow",
        default_rule="默认勾选「要求自由现金流 > 0」（金融/REITs/ETF 自动豁免）",
        recommended_range="覆盖倍数 ≥ 1.0x 表示完全靠自由现金流分红，无需借债",
        pitfall_note="如果一家公司连续几年利润好看但 FCF 为负（钱全压在应收账款或扩建工程上），它的高分红往往不可持续。",
    ),
    MetricDoc(
        key="total_mv",
        name="最低总市值 / 基金规模",
        category="2. 盈利质量与财务安全",
        plain_meaning=(
            "公司全部股份按最新股价计算的总市场价值。大市值红利龙头通常抗风险能力更强、流动性更好、不易被小资金操纵。"
        ),
        formula_latex=r"\text{Total Market Cap} = \text{总股本} \times \text{最新收盘价}",
        formula_summary="总股本 × 最新收盘价（A股单位：亿元；美股单位：十亿美元 B$）",
        data_source="A股 Tushare daily_basic.total_mv(万元×10000)；美股 yfinance marketCap",
        default_rule="A股 ≥ 100 亿元 ；美股 ≥ 5.0 B$（50亿美元）",
        recommended_range="保守养老底仓建议 A股 ≥ 200亿 ~ 500亿",
        pitfall_note="市值太小的公司容易受单一客户或地区政策冲击，不适合做长期财务自由的压舱石。",
    ),

    # ==== 3. 估值、低波动与行业过滤 ====
    MetricDoc(
        key="pe_ttm",
        name="最高 / 最低市盈率 PE (TTM)",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "按当前总市值买下整家公司，以过去 12 个月净利润需要多少年才能回本。系统默认设最低 PE ≥ 1 以剔除亏损企业。"
        ),
        formula_latex=r"\text{PE}_{TTM} = \frac{\text{最新股价}}{\text{过去12个月每股收益 (EPS}_{TTM}\text{)}}",
        formula_summary="最新股价 ÷ 滚动12个月EPS（即 总市值 ÷ TTM净利润）",
        data_source="A股 Tushare daily_basic.pe_ttm；美股 yfinance trailingPE",
        default_rule="A股 1.0 ~ 25.0 ；美股 1.0 ~ 35.0",
        recommended_range="传统红利价值股常见 6 ~ 18 倍；消费股息王 15 ~ 28 倍",
        pitfall_note="PE 过高（如 >35倍）意味着透支了未来多年成长，一旦业绩不及预期容易发生戴维斯双杀。",
    ),
    MetricDoc(
        key="pb",
        name="最高市净率 PB",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "股价与每股账面净资产的比值。对银行、电力、煤炭、铁路公路等重资产红利板块，低 PB 提供很强的资产清算安全垫。"
        ),
        formula_latex=r"\text{PB} = \frac{\text{最新股价}}{\text{最新每股净资产 (BPS)}}",
        formula_summary="最新股价 ÷ 每股净资产",
        data_source="A股 Tushare daily_basic.pb；美股 yfinance priceToBook",
        default_rule="A股 ≤ 5.0 ；美股 ≤ 12.0",
        recommended_range="银行/公用事业 0.5 ~ 2.5 ；轻资产消费龙头可放宽至 5 ~ 10",
        pitfall_note="若只买银行/能源可把 PB 收紧至 2.0，但若想同时纳入白酒/消费医药龙头，建议保留 5.0 避免误杀。",
    ),
    MetricDoc(
        key="annual_volatility",
        name="最高年化波动率 (% · 红利低波核心)",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "衡量股票过去一年每天涨跌幅的剧烈程度。年化波动率越低，说明股价走势越稳健、回撤越小、长期持有越拿得住。"
        ),
        formula_latex=r"\sigma_{\text{annual}} = \text{std}\!\left(\ln\frac{P_t}{P_{t-1}}\right) \times \sqrt{252} \times 100\%",
        formula_summary="近1年日对数收益率标准差 × √252 × 100%",
        data_source="基于过去 1 年日线收盘价实时计算并写入行情缓存",
        default_rule="A股 ≤ 45.0%（图片中你调成了 30.0% 更严格）；美股 ≤ 40.0%",
        recommended_range="稳健红利低波优选：15% ~ 30%",
        pitfall_note="若把最高波动率收紧到 25%~30%，部分周期性较强的煤炭/航运股会被过滤掉，留下更纯正的银行/水电/高速。",
    ),
    MetricDoc(
        key="industry_filters",
        name="行业白名单 / 行业黑名单 / ST 剔除",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "行业级宏观风控开关：黑名单一票否决高风险或强周期衰退行业；白名单留空代表“不限制”，填了则只看所选行业。"
        ),
        formula_latex=r"\text{Pass} \iff (\text{Industry} \notin \text{Blacklist}) \;\land\; (\text{Whitelist}=\emptyset \lor \text{Industry} \in \text{Whitelist})",
        formula_summary="不在黑名单 且（白名单为空 或 在白名单内）",
        data_source="A股 Tushare stock_basic.industry；美股 yfinance sector",
        default_rule="A股默认黑名单：房地产/全国地产/区域地产/园区开发/影视音像/互联网/软件服务",
        recommended_range="如想专注传统红利，可在白名单勾选水力发电、银行、煤炭开采、高速公路、白色家电等",
        pitfall_note="白名单和黑名单同时存在时，黑名单优先级同样生效；同时默认剔除名字含 ST/*ST 的风险警示股。",
    ),

    # ==== 4. 五维综合打分与评级 ====
    MetricDoc(
        key="total_score",
        name="五维综合打分权重与总分 (0~100分)",
        category="4. 五维综合打分与评级",
        plain_meaning=(
            "把通过硬性筛选的股票放到同一把尺子上打分排序。五大维度各自按区间线性/反向缩放到 0~100 分，再按你设定的相对权重加权平均。"
        ),
        formula_latex=r"\text{Total Score} = \frac{w_1 S_{\text{股息}} + w_2 S_{\text{持续}} + w_3 S_{\text{质量}} + w_4 S_{\text{安全}} + w_5 S_{\text{低波估值}}}{w_1 + w_2 + w_3 + w_4 + w_5}",
        formula_summary="五大子维度 0~100 分按滑块权重加权平均（默认权重 25 / 20 / 20 / 15 / 20）",
        data_source="core/screener.py _compute_scores",
        default_rule="股息率25 + 分红持续20 + ROE盈利20 + 安全现金流15 + 低估值低波20",
        recommended_range="总分支持相对权重，不必死凑 100；偏重收息可拉高股息率，偏重防守可拉高「低估值与低波」",
        pitfall_note="内部子维度权重明细：分红持续性=70%连续年数+30%CAGR；盈利质量=75%ROE+25%净利增速；安全=50%派息+50%FCF；低估低波=35%PE+20%PB+45%波动率。",
    ),
    MetricDoc(
        key="rating",
        name="综合评级 S / A / B / C",
        category="4. 五维综合打分与评级",
        plain_meaning=(
            "根据五维加权综合得分自动划定的质量梯队，方便在几十只通过筛选的股票里快速锁定第一梯队底仓。"
        ),
        formula_latex=r"\text{Rating} = \begin{cases} \text{S}, & \text{Score} \ge 82 \\ \text{A}, & 70 \le \text{Score} < 82 \\ \text{B}, & 58 \le \text{Score} < 70 \\ \text{C}, & \text{Score} < 58 \end{cases}",
        formula_summary="S(≥82) / A(70~81.9) / B(58~69.9) / C(<58)",
        data_source="由 total_score 自动映射",
        default_rule="S 级与 A 级为优先建仓观察池",
        recommended_range="建议核心底仓优先从 S/A 级、且无风险提示的标的中分散挑选",
        pitfall_note="评级高只代表各项指标综合均衡，建仓前仍需看行业分布，避免买进 5 只全都是银行股。",
    ),

    # ==== 5. 持仓红利税、YoC与财务自由 ====
    MetricDoc(
        key="cn_dividend_tax",
        name="A股差别化红利税 & 距降税(天)",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "中国A股对个人投资者实行按“实际持有期限”分三档征收的股息红利个人所得税。系统根据你录入的建仓日期实时计算每笔持仓当前税档与距下一降税档的倒计时天数。"
        ),
        formula_latex=r"\text{Tax Rate}_{CN}(d) = \begin{cases} 20\%, & d \le 30\text{ 天} \\ 10\%, & 31 \le d \le 365\text{ 天} \\ 0\%, & d > 365\text{ 天} \end{cases}",
        formula_summary="≤30天扣20%；31~365天扣10%；>365天 0%免税",
        data_source="core/tax_engine.py 根据 buy_date 实时计算",
        default_rule="精确按自然日计算持有天数，并给出「距降税(天)」提醒",
        recommended_range="尽量持有超过 365 天实现 0% 永久免税",
        pitfall_note="若同一只 A股分多批买入，务必在持仓页分开录入不同批次的建仓日期，避免卖早了补税。",
    ),
    MetricDoc(
        key="us_dividend_tax",
        name="美股预扣红利税 (W-8BEN)",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "中国税务居民通过合规美股券商签署 W-8BEN 表格后，美股公司派发股息时由券商从源头代扣代缴的预扣税。"
        ),
        formula_latex=r"\text{税后美股分红} = \text{税前分红} \times (1 - \text{预扣税率})",
        formula_summary="税前分红 × (1 - 10% 默认税率，支持单标覆盖)",
        data_source="全局默认 10%（可在推演器调整并保存），单只标的也支持税率覆盖",
        default_rule="默认 10.0%",
        recommended_range="W-8BEN 协定一般为 10%；部分特殊合伙企业(MLP)或非协定账户可能为 30%~37%",
        pitfall_note="美股部分高息基金若属于特殊税务结构，可在添加持仓时填写「美股税率覆盖(%)」精确扣减。",
    ),
    MetricDoc(
        key="yoc_vs_current_yield",
        name="税后现价股息率 vs 税后成本股息率 (YoC)",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "「现价股息率」看的是按今天市价算值不值得继续买；「成本股息率 YoC (Yield on Cost)」看的是按你当年买入本金算，每年能给你回多少真金白银。"
        ),
        formula_latex=r"\text{现价股息率}_{net} = \frac{\text{DPS}_{net}}{\text{现价}} \times 100\%,\quad \text{YoC}_{net} = \frac{\text{DPS}_{net}}{\text{持仓成本价}} \times 100\%",
        formula_summary="现价股息率 = 税后分红÷现价；YoC = 税后分红÷买入均价",
        data_source="core/portfolio_analytics.py 按持仓实时联动汇率与税引擎计算",
        default_rule="展示在持仓KPI卡片、持仓明细表与对比柱状图",
        recommended_range="长期拿住分红成长股，YoC 会逐年高于现价股息率",
        pitfall_note="不要因为某只老底仓涨高了、现价股息率降到 3% 就轻易卖掉——只要企业基本面没坏，你的 YoC 可能依然高达 6%~8%！",
    ),
    MetricDoc(
        key="freedom_ratio",
        name="财务自由度 (%)、目标本金与增资缺口",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "衡量你当前的被动红利现金流距离完全覆盖年度生活开销还有多远，以及按目前组合的净股息率，还需要再投入多少本金才能实现 100% 财务自由。"
        ),
        formula_latex=r"\text{自由度} = \frac{\text{税后年股息}_{CNY}}{\text{年生活支出}_{CNY}} \times 100\%,\quad \text{目标本金} = \frac{\text{年生活支出}}{\text{加权净股息率}}",
        formula_summary="自由度 = 年税后股息÷年生活费；增资缺口 = 目标本金 - 当前总市值",
        data_source="core/portfolio_analytics.py 跨币种汇率折算后汇总",
        default_rule="默认目标年生活支出 ¥120,000（可在页面底部推演器随时修改并保存）",
        recommended_range="分阶段目标：30%（覆盖基本房租/物业）→ 60%（半自由）→ 100%（完全财务自由）",
        pitfall_note="当组合税后股息率变化时，所需“目标本金”也会动态改变；若当前空仓，系统默认按 4.0% 估算目标本金。",
    ),
    MetricDoc(
        key="drip_and_calendar",
        name="30年 DRIP 复利推演 & 12个月现金流日历",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "DRIP 推演模拟“每年把领到的税后股息全部买回股票 + 每年新增定投”，同时考虑生活支出每年通胀上涨，找出两条线交叉的年份；"
            "现金流日历则按最近 2 年实际派息/除息月份权重，把全年分红拆分到 1~12 月。"
        ),
        formula_latex=r"D_{t+1} = D_t(1 + g_d) + (I_{\text{new}} + \mathbf{1}_{\text{DRIP}}\cdot D_t)\cdot y_{\text{net}},\quad E_{t+1} = E_t(1 + \pi)",
        formula_summary="下年股息 = 今年股息×(1+股息增速) + (新增定投+股息再投)×净股息率；支出按通胀递增",
        data_source="core/portfolio_analytics.py simulate_freedom_trajectory & build_dividend_calendar",
        default_rule="默认假设：股息年增长 5%、通胀率 2%、开启 DRIP 股息再投资",
        recommended_range="保守推演建议设：股息增长 3%~5%、通胀率 2%~3%",
        pitfall_note="日历预测依赖近两年派息月份分布，新上市或分红时间改期的公司会在更新缓存后自动修正月份分布。",
    ),
    MetricDoc(
        key="shareholder_yield",
        name="净回购率与股东总收益率 (Shareholder Yield %)",
        category="1. 分红收益与持续性",
        plain_meaning=(
            "许多美股科技巨头（如苹果、微软、谷歌）现金分红率看似不到 1%，但每年拿出几百亿美元回购并注销自家股票。"
            "「股东总收益率 = 现金股息率 + 净回购率」，才是衡量美股优质成长股真实回馈股东的隐形分红尺子。"
        ),
        formula_latex=r"\text{Shareholder Yield} = \text{Dividend Yield}_{TTM} + \frac{\text{年度股票净回购金额}}{\text{总市值}} \times 100\%",
        formula_summary="TTM股息率 + (年度股票净回购金额 ÷ 总市值 × 100%)",
        data_source="yfinance cashflow 表 Repurchase Of Capital Stock / Net Common Stock Issuance（缺失记 0%）",
        default_rule="在「美股优质成长」综合质量评分中占 15% 权重，缺失回购时自动记 0% 不报错",
        recommended_range="优质美股现金牛常见在 1.5% ~ 5.0%",
        pitfall_note="部分公司一边回购一边大额发员工期权，使用 Net Common Stock Issuance（净回购）更能剔除股权激励稀释。",
    ),
    MetricDoc(
        key="peg_ratio",
        name="市盈率相对盈利增长比率 (PEG)",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "将 PE 除以公司未来/预期盈利增长率，解决“好成长股 PE 天生偏高、直接卡死 PE 会错杀龙头”的问题。"
            "PEG ≈ 1 代表估值与增速匹配，PEG > 2 提示买贵风险。"
        ),
        formula_latex=r"\text{PEG} = \frac{\text{PE}}{\text{预期盈利增长率（\% 取值，如 15 代表 15\%）}}",
        formula_summary="PE ÷ 盈利年增速百分比",
        data_source="yfinance info.pegRatio / trailingPegRatio（偶发缺失时显示 N/A 并自动归一化评分）",
        default_rule="默认要求 PE ≤ 35 或 PEG ≤ 2.0（支持在规则面板切换校验模式）",
        recommended_range="0.8 ~ 2.0",
        pitfall_note="周期顶峰或超高速成长股的单一年度 PEG 容易失真，建议同时参考近 3~5 年营收与自由现金流 CAGR。",
    ),
    MetricDoc(
        key="etf_sharpe_percentile",
        name="ETF 夏普比率 (Sharpe) 与 3年价格分位数 (%)",
        category="3. 估值、低波动与行业过滤",
        plain_meaning=(
            "夏普比率衡量每承受 1 份波动风险能换来多少超过无风险利率(4%)的超额收益；"
            "3年价格分位数告诉你当前 ETF 价格处在过去 3 年最低点(0%)到最高点(100%)的什么位置，用于辅助定投择时。"
        ),
        formula_latex=r"\text{Sharpe}_{3Y} = \frac{\text{CAGR}_{3Y} - 4\%}{\sigma_{3Y}},\quad \text{3年分位} = \frac{P_{\text{现价}} - P_{3Y,\min}}{P_{3Y,\max} - P_{3Y,\min}} \times 100\%",
        formula_summary="夏普=(3年年化-4%)÷3年波动率；价格分位=(现价-3年最低)÷(3年最高-3年最低)",
        data_source="基于 yfinance 近 3~5 年日线复权收盘价计算",
        default_rule="轨道 B（核心 ETF 横向对比池）全量展示不淘汰，按 3 年年化收益与夏普排序",
        recommended_range="夏普 ≥ 0.8 属优秀；价格分位 ≤ 30% 适合积极定投，≥ 80% 建议分批慢买",
        pitfall_note="单边牛市中 3 年价格分位长期高于 85% 属正常现象，不能仅凭高分位做空，应结合定投节奏控制成本。",
    ),
    MetricDoc(
        key="three_pillar_swr",
        name="80/10/10 三支柱再平衡 & 4% SWR 综合自由度",
        category="5. 持仓红利税、YoC与财务自由",
        plain_meaning=(
            "把总资产划分为「A股红利低波 (80%) / 美股股息贵族 (10%) / 美股优质成长 (10%)」三支柱，"
            "任一资产偏离目标超过 ±3% 时自动提醒下一笔定投优先补买低配项；同时提供纯股息现金流自由度与含成长仓 4% 安全提取率(SWR)的综合自由度。"
        ),
        formula_latex=r"\text{综合自由度} = \frac{\text{年度税后股息} + \text{成长仓市值} \times \text{SWR}_{4\%}}{\text{年度生活支出}} \times 100\%",
        formula_summary="(年度税后股息 + 美股优质成长总市值 × 4% SWR) ÷ 年度生活支出 × 100%",
        data_source="core/portfolio_analytics.py 按三支柱分类与实时汇率自动汇总",
        default_rule="默认配比 80% / 10% / 10%，偏离阈值 ±3%，成长仓 SWR 4.0%（均可自定义保存）",
        recommended_range="安全提取率 SWR 建议设在 3.5% ~ 4.0%（遵循经典的 Trinity 4% 法则）",
        pitfall_note="口径一（纯股息）反映无需卖股即可花掉的现金；口径二（含 4% SWR）反映包含长期成长权益在内离财务自由的总进度。",
    ),
]


def get_categories() -> list[str]:
    """Return ordered list of metric categories."""
    return list(CATEGORIES)


def search_metrics(query: str = "", category: str = "全部分类") -> list[MetricDoc]:
    """Filter metric dictionary entries by category and keyword."""
    q = query.strip().lower()
    results: list[MetricDoc] = []
    for item in METRIC_DICTIONARY:
        if category and category != "全部分类" and item.category != category:
            continue
        if q:
            haystack = " ".join(
                [
                    item.key,
                    item.name,
                    item.category,
                    item.plain_meaning,
                    item.formula_summary,
                    item.default_rule,
                    item.pitfall_note,
                ]
            ).lower()
            if q not in haystack:
                continue
        results.append(item)
    return results
