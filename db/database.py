"""SQLite DatabaseManager with WAL mode and schema initialization."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import config


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS stocks_meta (
    market TEXT NOT NULL,
    symbol TEXT NOT NULL,
    name TEXT,
    industry TEXT,
    sector TEXT,
    area TEXT,
    list_date TEXT,
    currency TEXT,
    is_etf INTEGER DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (market, symbol)
);

CREATE TABLE IF NOT EXISTS market_quotes_cache (
    market TEXT NOT NULL,
    symbol TEXT NOT NULL,
    trade_date TEXT,
    close_price REAL,
    pe_ttm REAL,
    pb REAL,
    dv_ttm REAL,
    total_mv REAL,
    annual_volatility REAL,
    peg_ratio REAL,
    expense_ratio REAL,
    max_drawdown_1y REAL,
    max_drawdown_3y REAL,
    return_1y_cagr REAL,
    return_3y_cagr REAL,
    return_5y_cagr REAL,
    sharpe_ratio_3y REAL,
    price_percentile_3y REAL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (market, symbol)
);

CREATE TABLE IF NOT EXISTS dividend_history_cache (
    market TEXT NOT NULL,
    symbol TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    end_date TEXT NOT NULL,
    ann_date TEXT,
    ex_date TEXT,
    pay_date TEXT,
    div_proc TEXT,
    cash_div_pre_tax REAL,
    stk_div REAL DEFAULT 0.0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (market, symbol, end_date, div_proc, ex_date)
);

CREATE INDEX IF NOT EXISTS idx_div_hist_market_symbol
    ON dividend_history_cache (market, symbol);

CREATE TABLE IF NOT EXISTS financials_cache (
    market TEXT NOT NULL,
    symbol TEXT NOT NULL,
    report_period TEXT NOT NULL,
    roe REAL,
    roic REAL,
    netprofit_yoy REAL,
    revenue_yoy REAL,
    revenue_cagr REAL,
    fcf_cagr REAL,
    debt_to_assets REAL,
    debt_to_equity REAL,
    eps REAL,
    ocfps REAL,
    free_cashflow REAL,
    operating_cashflow REAL,
    capex REAL,
    payout_ratio REAL,
    buyback_yield REAL,
    shareholder_yield REAL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (market, symbol, report_period)
);

CREATE INDEX IF NOT EXISTS idx_fin_market_symbol
    ON financials_cache (market, symbol);

CREATE TABLE IF NOT EXISTS index_constituents_cache (
    index_code TEXT NOT NULL,
    symbol TEXT NOT NULL,
    weight REAL,
    trade_date TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (index_code, symbol)
);

CREATE TABLE IF NOT EXISTS fx_rates_cache (
    pair TEXT PRIMARY KEY,
    rate REAL NOT NULL,
    as_of_date TEXT,
    source TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolio_holdings (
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
    asset_category TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_portfolio_market_symbol
    ON portfolio_holdings (market, symbol);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class DatabaseManager:
    """Manages SQLite connections, WAL configuration, and schema lifecycle."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else config.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connection() as conn:
            conn.executescript(SCHEMA_SQL)
            self._migrate_schema(conn)

    @staticmethod
    def _migrate_schema(conn: sqlite3.Connection) -> None:
        """Idempotently add new columns to existing SQLite tables without touching user data."""
        migrations: dict[str, list[tuple[str, str]]] = {
            "market_quotes_cache": [
                ("peg_ratio", "REAL"),
                ("expense_ratio", "REAL"),
                ("max_drawdown_1y", "REAL"),
                ("max_drawdown_3y", "REAL"),
                ("return_1y_cagr", "REAL"),
                ("return_3y_cagr", "REAL"),
                ("return_5y_cagr", "REAL"),
                ("sharpe_ratio_3y", "REAL"),
                ("price_percentile_3y", "REAL"),
            ],
            "financials_cache": [
                ("roic", "REAL"),
                ("revenue_cagr", "REAL"),
                ("fcf_cagr", "REAL"),
                ("buyback_yield", "REAL"),
                ("shareholder_yield", "REAL"),
            ],
            "portfolio_holdings": [
                ("asset_category", "TEXT DEFAULT ''"),
            ],
        }

        for table, cols in migrations.items():
            existing = {
                row["name"]
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for col_name, col_type in cols:
                if col_name not in existing:
                    try:
                        conn.execute(
                            f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"
                        )
                    except sqlite3.OperationalError:
                        # Column already exists under concurrent init
                        pass

        # Backfill empty asset_category on existing portfolio rows safely
        rows = conn.execute(
            "SELECT id, market, symbol, asset_category FROM portfolio_holdings"
        ).fetchall()
        for r in rows:
            cur_cat = (r["asset_category"] or "").strip()
            if not cur_cat:
                inferred = config.infer_default_asset_category(r["market"], r["symbol"])
                conn.execute(
                    "UPDATE portfolio_holdings SET asset_category = ? WHERE id = ?",
                    (inferred, r["id"]),
                )
