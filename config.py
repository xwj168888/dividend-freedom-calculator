"""Global configuration for Dividend Freedom App.

Pure Python configuration module with zero UI framework dependencies,
designed for easy reuse in a future FastAPI + React/Next.js backend.
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

_raw_db_path = os.getenv("DB_PATH", "data/dividend_freedom.db")
DB_PATH = Path(_raw_db_path) if Path(_raw_db_path).is_absolute() else (BASE_DIR / _raw_db_path)

TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", "").strip()
TUSHARE_CALLS_PER_MINUTE = int(os.getenv("TUSHARE_CALLS_PER_MINUTE", "150"))
TUSHARE_DETAIL_CALLS_PER_MINUTE = int(os.getenv("TUSHARE_DETAIL_CALLS_PER_MINUTE", "55"))
US_DEFAULT_WITHHOLDING_TAX = float(os.getenv("US_DEFAULT_WITHHOLDING_TAX", "0.10"))

# Cache TTL defaults (in days / hours)
META_CACHE_TTL_DAYS = 7
DETAIL_CACHE_TTL_DAYS = 7
US_CACHE_TTL_DAYS = 3
FX_CACHE_TTL_HOURS = 6
DEFAULT_USD_CNY_FALLBACK = 7.10

# Industry classifications for special financial-sector exemptions (e.g. debt/FCF rules)
CN_FINANCIAL_INDUSTRIES = [
    "银行",
    "保险",
    "多元金融",
    "证券",
]

CN_CLASSIC_DIVIDEND_WHITELIST = [
    "银行",
    "水力发电",
    "火力发电",
    "电力",
    "煤炭开采",
    "铁路运输",
    "路桥",
    "高速公路",
    "港口",
    "石油开采",
    "石油加工",
    "石油贸易",
    "家电",
    "白色家电",
    "食品",
    "白酒",
    "通信运营",
    "电信运营",
    "水务",
    "燃气",
    "出版",
]

CN_DEFAULT_INDUSTRY_BLACKLIST = [
    "房地产",
    "全国地产",
    "区域地产",
    "园区开发",
    "影视音像",
    "互联网",
    "软件服务",
]

US_FINANCIAL_SECTORS = [
    "Financial Services",
    "Real Estate",
]

US_DEFAULT_SECTOR_BLACKLIST: list[str] = []

DEFAULT_SCREENER_CONFIG = {
    "CN": {
        "pool": "hs300_csidiv",  # "csidiv_only", "hs300_csidiv", "all_a"
        "min_dividend_yield": 3.5,          # %
        "max_dividend_yield": 15.0,         # % trap guard
        "min_consecutive_div_years": 3,     # years
        "min_roe": 8.0,                     # %
        "max_payout_ratio": 85.0,           # %
        "min_payout_ratio": 15.0,           # %
        "max_debt_to_assets": 75.0,         # % (exempt for CN_FINANCIAL_INDUSTRIES)
        "max_pe_ttm": 25.0,
        "min_pe_ttm": 1.0,
        "max_pb": 5.0,
        "min_market_cap_yi": 100.0,         # 亿元 (10 billion CNY)
        "max_volatility": 45.0,             # % annualized
        "require_positive_fcf": True,       # exempt for CN_FINANCIAL_INDUSTRIES
        "exclude_st": True,
        "industry_whitelist": [],           # empty = allow all non-blacklisted
        "industry_blacklist": list(CN_DEFAULT_INDUSTRY_BLACKLIST),
    },
    "US": {
        "pool": "dividend_aristocrats_core",  # "dividend_aristocrats_core", "dividend_aristocrats_sp500"
        "min_dividend_yield": 2.0,          # %
        "max_dividend_yield": 12.0,         # %
        "min_consecutive_div_years": 5,     # years
        "min_roe": 10.0,                    # % (ETFs without ROE are auto-exempted)
        "max_payout_ratio": 90.0,           # %
        "min_payout_ratio": 10.0,           # %
        "max_debt_to_equity": 200.0,        # % (exempt for US_FINANCIAL_SECTORS)
        "max_pe_ttm": 35.0,
        "min_pe_ttm": 1.0,
        "max_pb": 12.0,
        "min_market_cap_billion": 5.0,      # Billion USD
        "max_volatility": 40.0,             # % annualized
        "require_positive_fcf": True,       # exempt for US_FINANCIAL_SECTORS / ETFs
        "sector_whitelist": [],
        "sector_blacklist": list(US_DEFAULT_SECTOR_BLACKLIST),
    },
}

DEFAULT_SCORE_WEIGHTS = {
    "dividend_yield": 25.0,         # 股息率吸引力
    "dividend_stability": 20.0,     # 连续分红与股息增长
    "profitability_quality": 20.0,  # ROE 与盈利成长
    "safety_cashflow": 15.0,        # 派息率安全垫与自由现金流覆盖
    "valuation_low_vol": 20.0,      # 低估值与低波动防守性
}

# Fallback A-share dividend blue chips when index_weight API is unavailable or empty
CN_FALLBACK_POOL = [
    "600900.SH",  # 长江电力
    "601088.SH",  # 中国神华
    "600036.SH",  # 招商银行
    "601398.SH",  # 工商银行
    "601288.SH",  # 农业银行
    "601939.SH",  # 建设银行
    "601988.SH",  # 中国银行
    "600028.SH",  # 中国石化
    "601857.SH",  # 中国石油
    "600519.SH",  # 贵州茅台
    "000333.SZ",  # 美的集团
    "000651.SZ",  # 格力电器
    "601006.SH",  # 大秦铁路
    "600377.SH",  # 宁沪高速
    "600016.SH",  # 民生银行
    "601166.SH",  # 兴业银行
    "600919.SH",  # 江苏银行
    "601318.SH",  # 中国平安
    "600887.SH",  # 伊利股份
    "601225.SH",  # 陕西煤业
    "600019.SH",  # 宝钢股份
    "600585.SH",  # 海螺水泥
    "601728.SH",  # 中国电信
    "600941.SH",  # 中国移动
    "600050.SH",  # 中国联通
    "601668.SH",  # 中国建筑
    "601800.SH",  # 中国交建
    "600674.SH",  # 川投能源
    "600886.SH",  # 国投电力
    "000001.SZ",  # 平安银行
    "601658.SH",  # 邮储银行
    "601328.SH",  # 交通银行
    "600011.SH",  # 华能国际
    "601919.SH",  # 中远海控
    "600795.SH",  # 国电电力
]

# US Core Dividend Aristocrats & High-Quality Dividend ETFs (~32 tickers)
US_DIVIDEND_ARISTOCRATS_CORE = [
    "JNJ", "PG", "KO", "PEP", "MCD", "WMT", "ABBV", "CVX",
    "XOM", "IBM", "CAT", "CL", "KMB", "LOW", "HD", "ADP",
    "ITW", "EMR", "ED", "NEE", "SO", "DUK", "O", "AFL",
    "CB", "TROW", "ABT", "GD", "VZ", "MO", "SCHD", "VYM",
]

# Extended US S&P 500 + Dividend Aristocrats representative pool (~66 tickers)
US_SP500_ARISTOCRATS_POOL = list(dict.fromkeys(
    US_DIVIDEND_ARISTOCRATS_CORE + [
        "MMM", "SYY", "TGT", "DOV", "GWW", "PPG", "SHW", "APD",
        "ECL", "LIN", "NUE", "AEP", "D", "FRT", "ESS", "BEN",
        "CINF", "SJM", "HRL", "MKC", "MDT", "BDX", "CAH", "GPC",
        "T", "PM", "JPM", "BAC", "TXN", "AVGO", "MSFT", "AAPL",
        "DGRO", "HDV",
    ]
))

# Chinese display names for US Dividend Aristocrats, ETFs, and popular dividend stocks
US_TICKER_CN_NAMES: dict[str, str] = {
    # Core 32
    "JNJ": "强生",
    "PG": "宝洁",
    "KO": "可口可乐",
    "PEP": "百事可乐",
    "MCD": "麦当劳",
    "WMT": "沃尔玛",
    "ABBV": "艾伯维",
    "CVX": "雪佛龙",
    "XOM": "埃克森美孚",
    "IBM": "IBM(国际商业机器)",
    "CAT": "卡特彼勒",
    "CL": "高露洁",
    "KMB": "金佰利",
    "LOW": "劳氏",
    "HD": "家得宝",
    "ADP": "自动数据处理",
    "ITW": "伊利诺伊工具",
    "EMR": "艾默生电气",
    "ED": "联合爱迪生",
    "NEE": "新纪元能源",
    "SO": "南方公司",
    "DUK": "杜克能源",
    "O": "Realty Income(月息房地产信托)",
    "AFL": "美国家庭人寿保险",
    "CB": "安达保险",
    "TROW": "普信集团",
    "ABT": "雅培",
    "GD": "通用动力",
    "VZ": "威瑞森通信",
    "MO": "奥驰亚",
    "SCHD": "嘉信美国红利股ETF",
    "VYM": "领航高股息收益ETF",
    # Extended SP500 pool (34 more)
    "MMM": "3M公司",
    "SYY": "西斯科食品",
    "TGT": "塔吉特",
    "DOV": "都福集团",
    "GWW": "固安捷",
    "PPG": "PPG工业",
    "SHW": "宣伟涂料",
    "APD": "空气化工产品",
    "ECL": "艺康集团",
    "LIN": "林德气体",
    "NUE": "纽柯钢铁",
    "AEP": "美国电力",
    "D": "道明尼资源",
    "FRT": "联邦房地产投资信托",
    "ESS": "埃塞克斯房地产信托",
    "BEN": "富兰克林资源",
    "CINF": "辛辛那提金融",
    "SJM": "斯味可食品",
    "HRL": "荷美尔食品",
    "MKC": "味好美",
    "MDT": "美敦力",
    "BDX": "碧迪医疗",
    "CAH": "康德乐医药",
    "GPC": "普莱斯汽车配件",
    "T": "AT&T(美国电话电报)",
    "PM": "菲利普莫里斯",
    "JPM": "摩根大通",
    "BAC": "美国银行",
    "TXN": "德州仪器",
    "AVGO": "博通",
    "MSFT": "微软",
    "AAPL": "苹果",
    "DGRO": "安硕核心红利成长ETF",
    "HDV": "安硕核心高股息ETF",
    # Popular extra US dividend stocks & ETFs
    "JEPI": "摩根大通股票溢价收益ETF",
    "JEPQ": "摩根大通纳斯达克溢价收益ETF",
    "VIG": "领航红利增长ETF",
    "NOBL": "标普500股息贵族ETF",
    "SPYD": "标普500高股息ETF",
    "QYLD": "纳指100备兑看涨期权ETF",
    "MAIN": "Main Street Capital(月息BDC)",
    "STAG": "STAG工业房地产信托(月息)",
    "WPC": "W. P. Carey(工业净租赁REIT)",
    "VICI": "VICI Properties(体验地产REIT)",
    "PFE": "辉瑞",
    "MRK": "默沙东",
    "BMY": "百时美施贵宝",
    "AMGN": "安进",
    "UNH": "联合健康",
    "CSCO": "思科",
    "INTC": "英特尔",
    "QCOM": "高通",
    "COST": "好市多",
    "SBUX": "星巴克",
    "NKE": "耐克",
    "DIS": "迪士尼",
    "UPS": "联合包裹",
    "LMT": "洛克希德马丁",
    "RTX": "雷神技术",
    "HON": "霍尼韦尔",
    "UNP": "联合太平洋铁路",
    "WM": "美国废物管理",
    "AMT": "美国电塔",
    "PLD": "普洛斯物流地产",
    "SPG": "西蒙地产",
    "KMI": "金德尔摩根",
    "ENB": "安桥能源",
    "EPD": "Enterprise能源管道",
    "COP": "康菲石油",
    "SLB": "斯伦贝谢",
    "BTI": "英美烟草",
    "UL": "联合利华",
    "NVO": "诺和诺德",
    "TSM": "台积电",
    "WFC": "富国银行",
    "C": "花旗集团",
    "GS": "高盛",
    "BLK": "贝莱德",
    "SCHW": "嘉信理财",
    "MDLZ": "亿滋国际",
    "KHC": "卡夫亨氏",
    "GIS": "通用磨坊",
    "CVS": "CVS健康",
    "WBA": "沃尔格林联合博姿",
    "CMCSA": "康卡斯特",
    # US Quality Growth Pool & Core ETFs
    "BRK-B": "伯克希尔哈撒韦(B股)",
    "BRK-A": "伯克希尔哈撒韦(A股)",
    "GOOGL": "谷歌(Alphabet)",
    "AMZN": "亚马逊",
    "NVDA": "英伟达",
    "META": "Meta(脸书)",
    "V": "Visa(维萨)",
    "MA": "万事达(Mastercard)",
    "LLY": "礼来制药",
    "ORCL": "甲骨文",
    "ISRG": "直觉外科",
    "SPGI": "标普全球",
    "INTU": "直觉软件(Intuit)",
    "ADBE": "奥多比(Adobe)",
    "NFLX": "奈飞(Netflix)",
    "ACN": "埃森哲",
    "NOW": "ServiceNow",
    "TMO": "赛默飞世尔",
    "BKNG": "Booking(缤客)",
    "MCK": "麦克森",
    "KLAC": "科磊半导体",
    "ASML": "阿斯麦",
    "MCO": "穆迪",
    "QQQ": "纳斯达克100ETF(QQQ)",
    "QQQM": "纳斯达克100低费率ETF(QQQM)",
    "VOO": "领航标普500ETF(VOO)",
    "SPY": "SPDR标普500ETF(SPY)",
    "SCHG": "嘉信美国大盘成长ETF",
    "VGT": "领航信息技术ETF",
    "QUAL": "安硕MSCI美国质量因子ETF",
    "SMH": "VanEck半导体ETF",
    "VUG": "领航美国成长股ETF",
}

US_QUALITY_GROWTH_POOL = [
    "BRK-B", "MSFT", "AAPL", "GOOGL", "AMZN", "NVDA", "META", "V",
    "MA", "COST", "UNH", "LLY", "AVGO", "ORCL", "ISRG", "SPGI",
    "INTU", "ADBE", "HD", "NFLX", "LIN", "ACN", "NOW", "TMO",
    "BKNG", "MCK", "KLAC", "ASML", "TSM", "MCO",
]

US_CORE_ETF_POOL = [
    "QQQ", "QQQM", "VOO", "SPY", "SCHG", "VGT", "QUAL", "SMH", "VUG",
]

ASSET_CATEGORY_LABELS = {
    "CN_DIVIDEND": "A股红利低波",
    "US_DIVIDEND": "美股-股息贵族",
    "US_GROWTH": "美股-优质成长",
}


def infer_default_asset_category(market: str, symbol: str) -> str:
    """Infer default 3-pillar asset category for a holding."""
    mkt = (market or "").upper().strip()
    sym = (symbol or "").upper().strip()
    if mkt == "CN":
        return "CN_DIVIDEND"
    if sym in set(US_QUALITY_GROWTH_POOL) or sym in set(US_CORE_ETF_POOL):
        if sym not in set(US_DIVIDEND_ARISTOCRATS_CORE):
            return "US_GROWTH"
    return "US_DIVIDEND"


DEFAULT_US_GROWTH_CONFIG = {
    "min_roe": 15.0,                    # % (prefers ROIC when available)
    "min_growth_cagr": 8.0,             # % (Revenue CAGR or FCF CAGR)
    "max_pe_ttm": 35.0,
    "max_peg": 2.0,
    "valuation_mode": "pe_or_peg",      # "pe_or_peg", "pe_only", "peg_only", "both"
    "max_debt_to_equity": 150.0,        # % (exempt for financials)
    "require_positive_fcf": True,       # exempt for financials
    "max_volatility": 40.0,             # % annualized
    "max_drawdown": 35.0,               # % max drawdown (1Y/3Y)
    "financial_giant_exemption": True,  # special exemption for BRK-B & banks/insurers
    "financial_max_pb": 1.8,
    "financial_min_roe": 10.0,
    "min_market_cap_billion": 20.0,     # Billion USD
}

US_SECTOR_CN_NAMES: dict[str, str] = {
    "Healthcare": "医疗保健",
    "Consumer Defensive": "必选消费",
    "Consumer Cyclical": "可选消费",
    "Financial Services": "金融服务",
    "Industrials": "工业制造",
    "Utilities": "公用事业",
    "Energy": "能源",
    "Technology": "信息技术",
    "Real Estate": "房地产/REITs",
    "Communication Services": "通信服务",
    "Basic Materials": "基础材料",
    "ETF": "红利ETF",
    "Other": "其他",
}

DEFAULT_FREEDOM_SETTINGS = {
    "annual_expense_cny": 120000.0,
    "us_withholding_tax_rate": US_DEFAULT_WITHHOLDING_TAX,
    "annual_new_investment_cny": 60000.0,
    "expected_dividend_growth_rate": 0.05,
    "inflation_rate": 0.02,
    "reinvest_dividends": True,
    "display_currency": "CNY",
    "target_alloc_cn_dividend": 80.0,
    "target_alloc_us_dividend": 10.0,
    "target_alloc_us_growth": 10.0,
    "rebalance_threshold_pct": 3.0,
    "growth_swr_rate": 0.04,
}

SAMPLE_PORTFOLIO_HOLDINGS = [
    {
        "market": "CN",
        "symbol": "600900.SH",
        "name": "长江电力",
        "shares": 3000.0,
        "avg_cost": 24.50,
        "buy_date": "2024-05-15",
        "account_name": "A股养老账户",
        "notes": "水电红利核心底仓（持有超1年免税）",
    },
    {
        "market": "CN",
        "symbol": "601088.SH",
        "name": "中国神华",
        "shares": 2000.0,
        "avg_cost": 35.00,
        "buy_date": "2025-03-10",
        "account_name": "A股养老账户",
        "notes": "高现金流煤炭龙头",
    },
    {
        "market": "CN",
        "symbol": "600036.SH",
        "name": "招商银行",
        "shares": 2500.0,
        "avg_cost": 34.20,
        "buy_date": "2026-09-01",
        "account_name": "A股普通账户",
        "notes": "持有不足1年演示分档税率",
    },
    {
        "market": "US",
        "symbol": "SCHD",
        "name": "Schwab U.S. Dividend Equity ETF",
        "shares": 400.0,
        "avg_cost": 27.50,
        "buy_date": "2024-08-20",
        "account_name": "美股红利账户",
        "notes": "美股红利质量ETF核心底仓",
    },
    {
        "market": "US",
        "symbol": "JNJ",
        "name": "Johnson & Johnson",
        "shares": 80.0,
        "avg_cost": 156.00,
        "buy_date": "2024-11-12",
        "account_name": "美股红利账户",
        "notes": "医疗保健股息王",
    },
    {
        "market": "US",
        "symbol": "O",
        "name": "Realty Income",
        "shares": 150.0,
        "avg_cost": 55.00,
        "buy_date": "2025-06-05",
        "account_name": "美股月息账户",
        "notes": "每月分红REITs平滑现金流",
    },
]
