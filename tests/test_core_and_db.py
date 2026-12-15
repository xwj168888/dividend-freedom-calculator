"""Unit tests for DB/DAO, TaxEngine, DividendScreener, PortfolioAnalytics, and RateLimiter."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import config
from core.portfolio_analytics import PortfolioAnalytics
from core.screener import DividendScreener
from core.tax_engine import TaxEngine
from data_providers.rate_limiter import TokenBucketRateLimiter
from db.dao import MarketDataDAO, PortfolioDAO, SettingsDAO
from db.database import DatabaseManager


class TestDividendFreedomSystem(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test.db"
        self.db = DatabaseManager(self.db_path)
        self.market_dao = MarketDataDAO(self.db)
        self.portfolio_dao = PortfolioDAO(self.db)
        self.settings_dao = SettingsDAO(self.db)
        self.tax_engine = TaxEngine()
        self.screener = DividendScreener(self.market_dao)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_tax_engine_cn_boundaries_and_us_override(self) -> None:
        # <= 30 days -> 20%
        res_30 = self.tax_engine.calculate("CN", 1000.0, holding_days=30)
        self.assertAlmostEqual(res_30.tax_rate, 0.20)
        self.assertAlmostEqual(res_30.net_amount, 800.0)
        self.assertEqual(res_30.days_to_next_tier, 1)

        # 31 days -> 10%
        res_31 = self.tax_engine.calculate("CN", 1000.0, holding_days=31)
        self.assertAlmostEqual(res_31.tax_rate, 0.10)
        self.assertAlmostEqual(res_31.net_amount, 900.0)
        self.assertEqual(res_31.days_to_next_tier, 335)

        # 365 days -> 10%
        res_365 = self.tax_engine.calculate("CN", 1000.0, holding_days=365)
        self.assertAlmostEqual(res_365.tax_rate, 0.10)
        self.assertEqual(res_365.days_to_next_tier, 1)

        # 366 days -> 0%
        res_366 = self.tax_engine.calculate("CN", 1000.0, holding_days=366)
        self.assertAlmostEqual(res_366.tax_rate, 0.0)
        self.assertAlmostEqual(res_366.net_amount, 1000.0)
        self.assertEqual(res_366.days_to_next_tier, 0)

        # US default vs override
        us_def = self.tax_engine.calculate("US", 1000.0, default_us_rate=0.10)
        self.assertAlmostEqual(us_def.net_amount, 900.0)
        us_ovr = self.tax_engine.calculate("US", 1000.0, default_us_rate=0.10, override_rate=0.30)
        self.assertAlmostEqual(us_ovr.net_amount, 700.0)

    def test_db_dao_crud_and_stale_check(self) -> None:
        hid = self.portfolio_dao.add_holding(
            market="CN",
            symbol="600900",
            name="长江电力",
            shares=1000,
            avg_cost=25.0,
            buy_date="2024-01-01",
            account_name="养老仓",
        )
        holdings = self.portfolio_dao.list_holdings()
        self.assertEqual(len(holdings), 1)
        self.assertEqual(holdings[0]["id"], hid)

        self.portfolio_dao.update_holding(hid, shares=1500, avg_cost=24.0)
        updated = self.portfolio_dao.get_holding(hid)
        self.assertIsNotNone(updated)
        self.assertAlmostEqual(updated["shares"], 1500.0)

        # Freshness check
        self.market_dao.upsert_market_quotes(
            [{"market": "CN", "symbol": "600900.SH", "close_price": 28.5, "dv_ttm": 3.8}]
        )
        stale = self.market_dao.get_stale_symbols(
            "CN", ["600900.SH", "601088.SH"], "market_quotes_cache", max_age_days=7
        )
        self.assertEqual(stale, ["601088.SH"])

        self.assertTrue(self.portfolio_dao.delete_holding(hid))
        self.assertEqual(len(self.portfolio_dao.list_holdings()), 0)

    def test_screener_filtering_financial_exemption_and_scoring(self) -> None:
        cur_yr = date.today().year
        self.market_dao.upsert_stocks_meta(
            [
                {"market": "CN", "symbol": "600900.SH", "name": "长江电力", "industry": "水力发电"},
                {"market": "CN", "symbol": "600036.SH", "name": "招商银行", "industry": "银行"},
                {"market": "CN", "symbol": "000002.SZ", "name": "万科A", "industry": "全国地产"},
            ]
        )
        self.market_dao.upsert_market_quotes(
            [
                {"market": "CN", "symbol": "600900.SH", "close_price": 28.0, "pe_ttm": 18.0, "pb": 2.8, "dv_ttm": 3.8, "total_mv": 6.8e11, "annual_volatility": 16.5},
                {"market": "CN", "symbol": "600036.SH", "close_price": 36.0, "pe_ttm": 6.2, "pb": 0.9, "dv_ttm": 5.4, "total_mv": 9.0e11, "annual_volatility": 21.0},
                {"market": "CN", "symbol": "000002.SZ", "close_price": 8.0, "pe_ttm": 12.0, "pb": 0.5, "dv_ttm": 4.0, "total_mv": 9.5e10, "annual_volatility": 42.0},
            ]
        )
        for sym, dps in [("600900.SH", 0.95), ("600036.SH", 1.95), ("000002.SZ", 0.30)]:
            div_rows = [
                {
                    "fiscal_year": str(y),
                    "end_date": f"{y}1231",
                    "ex_date": f"{y+1}-07-10",
                    "pay_date": f"{y+1}-07-10",
                    "div_proc": "实施",
                    "cash_div_pre_tax": dps,
                }
                for y in range(cur_yr - 4, cur_yr)
            ]
            self.market_dao.replace_dividend_history("CN", sym, div_rows)

        self.market_dao.upsert_financials(
            [
                {"market": "CN", "symbol": "600900.SH", "report_period": f"{cur_yr-1}1231", "roe": 15.2, "debt_to_assets": 62.0, "eps": 1.35, "free_cashflow": 3.5e10, "netprofit_yoy": 8.0},
                # Bank has high debt_to_assets (91%) and negative/null FCF, should be exempted!
                {"market": "CN", "symbol": "600036.SH", "report_period": f"{cur_yr-1}1231", "roe": 15.8, "debt_to_assets": 91.5, "eps": 5.80, "free_cashflow": -1.0e10, "netprofit_yoy": 4.5},
                {"market": "CN", "symbol": "000002.SZ", "report_period": f"{cur_yr-1}1231", "roe": 6.0, "debt_to_assets": 78.0, "eps": 0.80, "free_cashflow": -5.0e9, "netprofit_yoy": -30.0},
            ]
        )

        res = self.screener.screen(
            "CN",
            ["600900.SH", "600036.SH", "000002.SZ"],
            screener_config=config.DEFAULT_SCREENER_CONFIG["CN"],
        )
        passed_syms = set(res.passed_df["symbol"].tolist())
        self.assertIn("600900.SH", passed_syms)
        self.assertIn("600036.SH", passed_syms)
        self.assertNotIn("000002.SZ", passed_syms)

    def test_portfolio_analytics_and_calendar(self) -> None:
        cur_yr = date.today().year
        long_ago = (date.today() - timedelta(days=500)).strftime("%Y-%m-%d")
        recent_buy = (date.today() - timedelta(days=10)).strftime("%Y-%m-%d")

        self.market_dao.upsert_stocks_meta(
            [
                {"market": "CN", "symbol": "600900.SH", "name": "长江电力", "industry": "水力发电"},
                {"market": "US", "symbol": "O", "name": "Realty Income", "industry": "REIT", "sector": "Real Estate"},
            ]
        )
        self.market_dao.upsert_market_quotes(
            [
                {"market": "CN", "symbol": "600900.SH", "close_price": 30.0, "dv_ttm": 4.0},
                {"market": "US", "symbol": "O", "close_price": 60.0, "dv_ttm": 5.0},
            ]
        )
        self.market_dao.replace_dividend_history(
            "CN",
            "600900.SH",
            [
                {
                    "fiscal_year": str(cur_yr - 1),
                    "end_date": f"{cur_yr-1}1231",
                    "ex_date": (date.today() - timedelta(days=60)).strftime("%Y-%m-%d"),
                    "pay_date": (date.today() - timedelta(days=55)).strftime("%Y-%m-%d"),
                    "div_proc": "实施",
                    "cash_div_pre_tax": 1.20,
                }
            ],
        )
        self.market_dao.replace_dividend_history(
            "US",
            "O",
            [
                {
                    "fiscal_year": str(cur_yr - 1),
                    "end_date": f"{cur_yr-1}-06-15",
                    "ex_date": (date.today() - timedelta(days=30)).strftime("%Y-%m-%d"),
                    "pay_date": (date.today() - timedelta(days=20)).strftime("%Y-%m-%d"),
                    "div_proc": "实施",
                    "cash_div_pre_tax": 3.00,
                }
            ],
        )

        self.portfolio_dao.add_holding("CN", "600900.SH", "长江电力", 1000, 20.0, long_ago)
        self.portfolio_dao.add_holding("US", "O", "Realty Income", 100, 50.0, recent_buy)

        analytics = PortfolioAnalytics(
            market_dao=self.market_dao,
            portfolio_dao=self.portfolio_dao,
            settings_dao=self.settings_dao,
        )
        df, summary = analytics.analyze_portfolio(
            freedom_settings={"annual_expense_cny": 12000.0, "us_withholding_tax_rate": 0.10},
            fx_rate_override=7.0,
        )
        # CN: 1000 * 1.20 * 1.0 (0% tax) = 1200 CNY; YoC = 1.20/20 = 6.0%
        # US: 100 * 3.00 * 0.90 (10% tax) * 7.0 = 1890 CNY
        self.assertAlmostEqual(summary.annual_net_div_cny, 3090.0, places=1)
        self.assertAlmostEqual(summary.freedom_ratio_pct, (3090.0 / 12000.0) * 100.0, places=1)
        cn_row = df[df["symbol"] == "600900.SH"].iloc[0]
        self.assertAlmostEqual(cn_row["yoc_net_pct"], 6.0, places=2)

        cal = analytics.build_dividend_calendar(df, fx_rate=7.0)
        self.assertAlmostEqual(
            float(cal.monthly_totals_df["total_net_cny"].sum()),
            summary.annual_net_div_cny,
            places=1,
        )

        traj, f_yr = analytics.simulate_freedom_trajectory(
            current_value_cny=500000.0,
            net_yield_pct=5.0,
            annual_expense_cny=50000.0,
            annual_new_investment_cny=50000.0,
            reinvest_dividends=True,
            max_years=20,
        )
        self.assertFalse(traj.empty)
        self.assertIsNotNone(f_yr)

    def test_rate_limiter_acquire(self) -> None:
        limiter = TokenBucketRateLimiter(calls_per_minute=600.0, burst=2)
        w1 = limiter.acquire()
        w2 = limiter.acquire()
        self.assertEqual(w1, 0.0)
        self.assertEqual(w2, 0.0)
        w3 = limiter.acquire()
        self.assertGreaterEqual(w3, 0.05)

    def test_data_dictionary_coverage_and_search(self) -> None:
        from core.data_dictionary import get_categories, search_metrics

        cats = get_categories()
        self.assertEqual(len(cats), 5)
        all_items = search_metrics()
        self.assertGreaterEqual(len(all_items), 20)
        for item in all_items:
            self.assertTrue(item.formula_latex.strip())
            self.assertTrue(item.plain_meaning.strip())

        vol_hits = search_metrics(query="波动率")
        self.assertTrue(any(m.key == "annual_volatility" for m in vol_hits))
        roe_hits = search_metrics(query="ROE", category=cats[1])
        self.assertTrue(any(m.key == "roe" for m in roe_hits))

    def test_us_chinese_names_and_screener_output(self) -> None:
        for sym in config.US_SP500_ARISTOCRATS_POOL:
            self.assertIn(sym, config.US_TICKER_CN_NAMES)
            self.assertTrue(config.US_TICKER_CN_NAMES[sym].strip())

        cur_yr = date.today().year
        self.market_dao.upsert_stocks_meta(
            [{"market": "US", "symbol": "SCHD", "name": "Schwab U.S. Dividend Equity ETF", "sector": "ETF", "is_etf": 1}]
        )
        self.market_dao.upsert_market_quotes(
            [{"market": "US", "symbol": "SCHD", "close_price": 28.0, "pe_ttm": 16.0, "dv_ttm": 3.5, "total_mv": 6.0e10, "annual_volatility": 14.0}]
        )
        self.market_dao.replace_dividend_history(
            "US",
            "SCHD",
            [
                {
                    "fiscal_year": str(y),
                    "end_date": f"{y}-12-15",
                    "ex_date": f"{y}-12-15",
                    "pay_date": f"{y}-12-20",
                    "div_proc": "实施",
                    "cash_div_pre_tax": 0.98,
                }
                for y in range(cur_yr - 6, cur_yr + 1)
            ],
        )
        res = self.screener.screen("US", ["SCHD"], config.DEFAULT_SCREENER_CONFIG["US"])
        self.assertEqual(len(res.all_df), 1)
        row = res.all_df.iloc[0]
        self.assertEqual(row["cn_name"], "嘉信美国红利股ETF")
        self.assertEqual(row["sector_cn"], "红利ETF")

    def test_lossless_sqlite_migration_from_old_schema(self) -> None:
        import sqlite3

        old_db_path = Path(self.tmp_dir.name) / "legacy.db"
        conn = sqlite3.connect(str(old_db_path))
        conn.executescript(
            """
            CREATE TABLE market_quotes_cache (
                market TEXT NOT NULL,
                symbol TEXT NOT NULL,
                trade_date TEXT,
                close_price REAL,
                pe_ttm REAL,
                pb REAL,
                dv_ttm REAL,
                total_mv REAL,
                annual_volatility REAL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (market, symbol)
            );
            CREATE TABLE financials_cache (
                market TEXT NOT NULL,
                symbol TEXT NOT NULL,
                report_period TEXT NOT NULL,
                roe REAL,
                netprofit_yoy REAL,
                revenue_yoy REAL,
                debt_to_assets REAL,
                debt_to_equity REAL,
                eps REAL,
                ocfps REAL,
                free_cashflow REAL,
                operating_cashflow REAL,
                capex REAL,
                payout_ratio REAL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (market, symbol, report_period)
            );
            CREATE TABLE portfolio_holdings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT,
                shares REAL NOT NULL,
                avg_cost REAL NOT NULL,
                buy_date TEXT NOT NULL,
                account_name TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                us_tax_rate_override REAL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO portfolio_holdings
                (market, symbol, name, shares, avg_cost, buy_date, account_name, notes, created_at, updated_at)
            VALUES
                ('CN', '600900.SH', '长江电力', 1000, 25.0, '2024-01-01', 'A股仓', 'old', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z'),
                ('US', 'BRK-B', '伯克希尔', 10, 400.0, '2025-01-01', '美股仓', 'old', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z');
            """
        )
        conn.commit()
        conn.close()

        # Run DatabaseManager on legacy DB
        migrated_db = DatabaseManager(old_db_path)
        pdao = PortfolioDAO(migrated_db)
        rows = pdao.list_holdings()
        self.assertEqual(len(rows), 2)
        cat_map = {r["symbol"]: r["asset_category"] for r in rows}
        self.assertEqual(cat_map["600900.SH"], "CN_DIVIDEND")
        self.assertEqual(cat_map["BRK-B"], "US_GROWTH")

    def test_us_growth_screener_brk_exemption_null_normalization_and_etf_pool(self) -> None:
        from core.growth_screener import USGrowthScreener

        for sym in config.US_QUALITY_GROWTH_POOL + config.US_CORE_ETF_POOL:
            self.assertIn(sym, config.US_TICKER_CN_NAMES)
            self.assertTrue(config.US_TICKER_CN_NAMES[sym].strip())

        self.market_dao.upsert_stocks_meta(
            [
                {"market": "US", "symbol": "BRK-B", "name": "Berkshire Hathaway", "sector": "Financial Services", "is_etf": 0},
                {"market": "US", "symbol": "MSFT", "name": "Microsoft", "sector": "Technology", "is_etf": 0},
                {"market": "US", "symbol": "QQQ", "name": "Invesco QQQ", "sector": "ETF", "is_etf": 1},
            ]
        )
        self.market_dao.upsert_market_quotes(
            [
                {
                    "market": "US", "symbol": "BRK-B", "close_price": 480.0, "pe_ttm": 16.0, "pb": 1.65,
                    "dv_ttm": 0.0, "total_mv": 1.0e12, "annual_volatility": 17.0,
                    "peg_ratio": None, "max_drawdown_1y": 14.0,
                },
                {
                    "market": "US", "symbol": "MSFT", "close_price": 420.0, "pe_ttm": 32.0, "pb": 10.0,
                    "dv_ttm": 0.8, "total_mv": 3.1e12, "annual_volatility": 22.0,
                    "peg_ratio": None, "max_drawdown_1y": 18.0,  # Null PEG should still normalize cleanly
                },
                {
                    "market": "US", "symbol": "QQQ", "close_price": 510.0, "pe_ttm": 28.0, "dv_ttm": 0.5,
                    "expense_ratio": 0.18, "return_1y_cagr": 24.0, "return_3y_cagr": 18.5,
                    "return_5y_cagr": 17.2, "sharpe_ratio_3y": 0.85, "max_drawdown_3y": 32.0,
                    "price_percentile_3y": 82.0,
                },
            ]
        )
        self.market_dao.upsert_financials(
            [
                # BRK-B has ROE 10.6% (<15%) and high D/E, should PASS via financial giant exemption!
                {"market": "US", "symbol": "BRK-B", "report_period": "2025TTM", "roe": 10.6, "debt_to_equity": 190.0, "revenue_cagr": 9.0, "buyback_yield": 0.0, "shareholder_yield": 0.0},
                {"market": "US", "symbol": "MSFT", "report_period": "2025TTM", "roe": 34.0, "roic": 28.0, "debt_to_equity": 30.0, "free_cashflow": 6e10, "revenue_cagr": 14.0, "fcf_cagr": 15.0, "buyback_yield": 0.7, "shareholder_yield": 1.5},
            ]
        )

        gs = USGrowthScreener(self.market_dao)
        res_a = gs.screen_quality_growth(["BRK-B", "MSFT"], config.DEFAULT_US_GROWTH_CONFIG)
        passed_syms = set(res_a.passed_df["symbol"].tolist())
        self.assertIn("BRK-B", passed_syms)
        self.assertIn("MSFT", passed_syms)
        self.assertTrue(all(res_a.passed_df["total_score"] > 0))

        res_b = gs.compare_core_etfs(["QQQ"])
        self.assertEqual(len(res_b.df), 1)
        self.assertEqual(res_b.df.iloc[0]["cn_name"], "纳斯达克100ETF(QQQ)")
        self.assertAlmostEqual(res_b.df.iloc[0]["expense_ratio"], 0.18, places=2)

    def test_portfolio_80_10_10_rebalance_and_dual_freedom_bars(self) -> None:
        self.market_dao.upsert_market_quotes(
            [
                {"market": "CN", "symbol": "600900.SH", "close_price": 30.0, "dv_ttm": 4.0},
                {"market": "US", "symbol": "SCHD", "close_price": 30.0, "dv_ttm": 3.5},
                {"market": "US", "symbol": "QQQ", "close_price": 500.0, "dv_ttm": 0.5},
            ]
        )
        long_ago = (date.today() - timedelta(days=500)).strftime("%Y-%m-%d")
        # 500k CN (50%), 100k US_DIV (10%), 400k US_GROWTH (40%) -> CN under by 30%, US_GROWTH over by +30%
        self.portfolio_dao.add_holding("CN", "600900.SH", "长江电力", 16666.67, 25.0, long_ago, asset_category="CN_DIVIDEND")
        self.portfolio_dao.add_holding("US", "SCHD", "SCHD", 476.19, 25.0, long_ago, asset_category="US_DIVIDEND")
        self.portfolio_dao.add_holding("US", "QQQ", "QQQ", 114.2857, 400.0, long_ago, asset_category="US_GROWTH")

        analytics = PortfolioAnalytics(self.market_dao, self.portfolio_dao, self.settings_dao)
        _, summary = analytics.analyze_portfolio(
            freedom_settings={
                "annual_expense_cny": 100000.0,
                "target_alloc_cn_dividend": 80.0,
                "target_alloc_us_dividend": 10.0,
                "target_alloc_us_growth": 10.0,
                "rebalance_threshold_pct": 3.0,
                "growth_swr_rate": 0.04,
            },
            fx_rate_override=7.0,
        )
        self.assertGreater(summary.combined_freedom_ratio_pct, summary.freedom_ratio_pct)
        self.assertGreater(summary.growth_swr_annual_cny, 15000.0)
        self.assertTrue(len(summary.rebalance_alerts) >= 2)
        self.assertTrue(any("A股红利低波" in msg for msg in summary.rebalance_alerts))

    def test_portfolio_consolidates_multi_lot_same_symbol(self) -> None:
        cur_yr = date.today().year
        long_ago = (date.today() - timedelta(days=400)).strftime("%Y-%m-%d")
        recent_buy = (date.today() - timedelta(days=5)).strftime("%Y-%m-%d")

        self.market_dao.upsert_stocks_meta(
            [
                {"market": "CN", "symbol": "600741.SH", "name": "华域汽车", "industry": "汽车零部件"},
                {"market": "US", "symbol": "SCHD", "name": "Schwab U.S. Dividend Equity ETF", "sector": "ETF", "is_etf": 1},
            ]
        )
        self.market_dao.upsert_market_quotes(
            [
                {"market": "CN", "symbol": "600741.SH", "close_price": 16.0, "dv_ttm": 6.25},
                {"market": "US", "symbol": "SCHD", "close_price": 30.0, "dv_ttm": 4.0},
            ]
        )
        self.market_dao.replace_dividend_history(
            "CN",
            "600741.SH",
            [
                {
                    "fiscal_year": str(cur_yr - 1),
                    "end_date": f"{cur_yr-1}1231",
                    "ex_date": (date.today() - timedelta(days=40)).strftime("%Y-%m-%d"),
                    "pay_date": (date.today() - timedelta(days=35)).strftime("%Y-%m-%d"),
                    "div_proc": "实施",
                    "cash_div_pre_tax": 1.00,
                }
            ],
        )
        self.market_dao.replace_dividend_history(
            "US",
            "SCHD",
            [
                {
                    "fiscal_year": str(cur_yr - 1),
                    "end_date": f"{cur_yr-1}-12-15",
                    "ex_date": (date.today() - timedelta(days=30)).strftime("%Y-%m-%d"),
                    "pay_date": (date.today() - timedelta(days=20)).strftime("%Y-%m-%d"),
                    "div_proc": "实施",
                    "cash_div_pre_tax": 1.20,
                }
            ],
        )

        # Two CN lots of 600741.SH with different dates/prices/tax tiers
        # Lot 1: 10000 shares @ 15.0, >1 year (0% tax) -> gross=10000, net=10000
        # Lot 2: 2000 shares @ 18.0, 5 days (20% tax) -> gross=2000, net=1600, days_to_next_tier=26
        self.portfolio_dao.add_holding("CN", "600741.SH", "华域汽车", 10000, 15.0, long_ago, account_name="主账户")
        self.portfolio_dao.add_holding("CN", "600741.SH", "华域汽车", 2000, 18.0, recent_buy, account_name="定投账户")
        # Two US lots of SCHD with same tax tier (10% default)
        self.portfolio_dao.add_holding("US", "SCHD", "SCHD", 100, 25.0, long_ago, asset_category="US_DIVIDEND")
        self.portfolio_dao.add_holding("US", "SCHD", "SCHD", 100, 29.0, recent_buy, asset_category="US_DIVIDEND")

        analytics = PortfolioAnalytics(self.market_dao, self.portfolio_dao, self.settings_dao)
        holdings_df, lots_df, summary = analytics.analyze_portfolio_detailed(
            freedom_settings={"annual_expense_cny": 100000.0, "us_withholding_tax_rate": 0.10},
            fx_rate_override=7.0,
        )

        self.assertEqual(len(lots_df), 4)
        self.assertEqual(len(lots_df["id"].unique()), 4)
        self.assertEqual(len(holdings_df), 2)
        self.assertEqual(summary.holdings_count, 2)

        cn_row = holdings_df[holdings_df["symbol"] == "600741.SH"].iloc[0]
        self.assertEqual(cn_row["lot_count"], 2)
        self.assertAlmostEqual(cn_row["shares"], 12000.0, places=2)
        # Weighted cost = (10000*15 + 2000*18) / 12000 = 186000 / 12000 = 15.5
        self.assertAlmostEqual(cn_row["avg_cost"], 15.5, places=4)
        self.assertAlmostEqual(cn_row["cost_cny"], 186000.0, places=2)
        self.assertAlmostEqual(cn_row["annual_gross_div_cny"], 12000.0, places=2)
        self.assertAlmostEqual(cn_row["annual_net_div_cny"], 11600.0, places=2)
        self.assertAlmostEqual(cn_row["yoc_net_pct"], 11600.0 / 186000.0 * 100.0, places=2)
        self.assertIn("分批综合", cn_row["tax_tier_label"])
        self.assertIn("(2笔)", cn_row["tax_tier_label"])
        self.assertEqual(int(cn_row["days_to_next_tier"]), 26)
        self.assertEqual(cn_row["account_name"], "主账户 / 定投账户")

        us_row = holdings_df[holdings_df["symbol"] == "SCHD"].iloc[0]
        self.assertEqual(us_row["lot_count"], 2)
        self.assertAlmostEqual(us_row["shares"], 200.0, places=2)
        self.assertAlmostEqual(us_row["avg_cost"], 27.0, places=4)
        self.assertEqual(us_row["tax_tier_label"], "美股预扣 10%")

        cal = analytics.build_dividend_calendar(holdings_df, fx_rate=7.0)
        self.assertEqual(len(cal.holding_monthly_matrix_df), 2)
        self.assertAlmostEqual(
            float(cal.monthly_totals_df["total_net_cny"].sum()),
            summary.annual_net_div_cny,
            places=1,
        )


if __name__ == "__main__":
    unittest.main()
