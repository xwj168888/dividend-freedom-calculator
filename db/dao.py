"""Data Access Objects (DAO) for market cache, portfolio holdings, and settings."""

from __future__ import annotations

import copy
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

import config
from db.database import DatabaseManager


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_float(value: Any, default: float | None = None) -> float | None:
    """Safely convert numpy/pandas scalars or strings to Python float."""
    if value is None:
        return default
    try:
        if pd.isna(value):
            return default
    except Exception:
        pass
    try:
        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return default
        return num
    except (TypeError, ValueError):
        return default


def to_int(value: Any, default: int | None = None) -> int | None:
    """Safely convert scalars to Python int."""
    num = to_float(value, None)
    if num is None:
        return default
    return int(round(num))


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def _placeholders(count: int) -> str:
    return ", ".join(["?"] * count)


class MarketDataDAO:
    """DAO for cached stock metadata, quotes, dividends, financials, index pools, and FX."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    # ---- stocks_meta ----
    def upsert_stocks_meta(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        records = [
            (
                str(r["market"]),
                str(r["symbol"]).upper(),
                r.get("name"),
                r.get("industry"),
                r.get("sector"),
                r.get("area"),
                r.get("list_date"),
                r.get("currency"),
                1 if r.get("is_etf") else 0,
                r.get("updated_at") or now,
            )
            for r in rows
        ]
        sql = """
            INSERT INTO stocks_meta
                (market, symbol, name, industry, sector, area, list_date, currency, is_etf, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market, symbol) DO UPDATE SET
                name=COALESCE(excluded.name, stocks_meta.name),
                industry=COALESCE(excluded.industry, stocks_meta.industry),
                sector=COALESCE(excluded.sector, stocks_meta.sector),
                area=COALESCE(excluded.area, stocks_meta.area),
                list_date=COALESCE(excluded.list_date, stocks_meta.list_date),
                currency=COALESCE(excluded.currency, stocks_meta.currency),
                is_etf=COALESCE(excluded.is_etf, stocks_meta.is_etf),
                updated_at=excluded.updated_at
        """
        with self.db.connection() as conn:
            conn.executemany(sql, records)
        return len(records)

    def get_stocks_meta(self, market: str, symbols: list[str] | None = None) -> pd.DataFrame:
        with self.db.connection() as conn:
            if symbols:
                syms = [s.upper() for s in symbols]
                sql = (
                    f"SELECT * FROM stocks_meta WHERE market = ? "
                    f"AND symbol IN ({_placeholders(len(syms))})"
                )
                return pd.read_sql_query(sql, conn, params=[market, *syms])
            return pd.read_sql_query(
                "SELECT * FROM stocks_meta WHERE market = ?",
                conn,
                params=[market],
            )

    # ---- market_quotes_cache ----
    def upsert_market_quotes(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        records = [
            (
                str(r["market"]),
                str(r["symbol"]).upper(),
                r.get("trade_date"),
                to_float(r.get("close_price")),
                to_float(r.get("pe_ttm")),
                to_float(r.get("pb")),
                to_float(r.get("dv_ttm")),
                to_float(r.get("total_mv")),
                to_float(r.get("annual_volatility")),
                to_float(r.get("peg_ratio")),
                to_float(r.get("expense_ratio")),
                to_float(r.get("max_drawdown_1y")),
                to_float(r.get("max_drawdown_3y")),
                to_float(r.get("return_1y_cagr")),
                to_float(r.get("return_3y_cagr")),
                to_float(r.get("return_5y_cagr")),
                to_float(r.get("sharpe_ratio_3y")),
                to_float(r.get("price_percentile_3y")),
                r.get("updated_at") or now,
            )
            for r in rows
        ]
        sql = """
            INSERT INTO market_quotes_cache
                (market, symbol, trade_date, close_price, pe_ttm, pb, dv_ttm, total_mv,
                 annual_volatility, peg_ratio, expense_ratio, max_drawdown_1y, max_drawdown_3y,
                 return_1y_cagr, return_3y_cagr, return_5y_cagr, sharpe_ratio_3y,
                 price_percentile_3y, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market, symbol) DO UPDATE SET
                trade_date=COALESCE(excluded.trade_date, market_quotes_cache.trade_date),
                close_price=COALESCE(excluded.close_price, market_quotes_cache.close_price),
                pe_ttm=COALESCE(excluded.pe_ttm, market_quotes_cache.pe_ttm),
                pb=COALESCE(excluded.pb, market_quotes_cache.pb),
                dv_ttm=COALESCE(excluded.dv_ttm, market_quotes_cache.dv_ttm),
                total_mv=COALESCE(excluded.total_mv, market_quotes_cache.total_mv),
                annual_volatility=COALESCE(excluded.annual_volatility, market_quotes_cache.annual_volatility),
                peg_ratio=COALESCE(excluded.peg_ratio, market_quotes_cache.peg_ratio),
                expense_ratio=COALESCE(excluded.expense_ratio, market_quotes_cache.expense_ratio),
                max_drawdown_1y=COALESCE(excluded.max_drawdown_1y, market_quotes_cache.max_drawdown_1y),
                max_drawdown_3y=COALESCE(excluded.max_drawdown_3y, market_quotes_cache.max_drawdown_3y),
                return_1y_cagr=COALESCE(excluded.return_1y_cagr, market_quotes_cache.return_1y_cagr),
                return_3y_cagr=COALESCE(excluded.return_3y_cagr, market_quotes_cache.return_3y_cagr),
                return_5y_cagr=COALESCE(excluded.return_5y_cagr, market_quotes_cache.return_5y_cagr),
                sharpe_ratio_3y=COALESCE(excluded.sharpe_ratio_3y, market_quotes_cache.sharpe_ratio_3y),
                price_percentile_3y=COALESCE(excluded.price_percentile_3y, market_quotes_cache.price_percentile_3y),
                updated_at=excluded.updated_at
        """
        with self.db.connection() as conn:
            conn.executemany(sql, records)
        return len(records)

    def update_volatility(self, market: str, symbol: str, annual_volatility: float | None) -> None:
        if annual_volatility is None:
            return
        with self.db.connection() as conn:
            conn.execute(
                """
                UPDATE market_quotes_cache
                SET annual_volatility = ?, updated_at = ?
                WHERE market = ? AND symbol = ?
                """,
                (to_float(annual_volatility), utc_now_iso(), market, symbol.upper()),
            )

    def get_market_quotes(self, market: str, symbols: list[str] | None = None) -> pd.DataFrame:
        with self.db.connection() as conn:
            if symbols:
                syms = [s.upper() for s in symbols]
                sql = (
                    f"SELECT * FROM market_quotes_cache WHERE market = ? "
                    f"AND symbol IN ({_placeholders(len(syms))})"
                )
                return pd.read_sql_query(sql, conn, params=[market, *syms])
            return pd.read_sql_query(
                "SELECT * FROM market_quotes_cache WHERE market = ?",
                conn,
                params=[market],
            )

    # ---- dividend_history_cache ----
    def replace_dividend_history(
        self, market: str, symbol: str, rows: list[dict[str, Any]]
    ) -> int:
        sym = symbol.upper()
        now = utc_now_iso()
        records = [
            (
                market,
                sym,
                str(r.get("fiscal_year") or ""),
                str(r.get("end_date") or ""),
                str(r.get("ann_date") or ""),
                str(r.get("ex_date") or ""),
                str(r.get("pay_date") or ""),
                str(r.get("div_proc") or ""),
                to_float(r.get("cash_div_pre_tax"), 0.0),
                to_float(r.get("stk_div"), 0.0),
                r.get("updated_at") or now,
            )
            for r in rows
        ]
        sql = """
            INSERT OR REPLACE INTO dividend_history_cache
                (market, symbol, fiscal_year, end_date, ann_date, ex_date, pay_date,
                 div_proc, cash_div_pre_tax, stk_div, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        with self.db.connection() as conn:
            conn.execute(
                "DELETE FROM dividend_history_cache WHERE market = ? AND symbol = ?",
                (market, sym),
            )
            if records:
                conn.executemany(sql, records)
        return len(records)

    def get_dividend_history(
        self, market: str, symbols: list[str] | None = None
    ) -> pd.DataFrame:
        with self.db.connection() as conn:
            if symbols:
                syms = [s.upper() for s in symbols]
                sql = (
                    f"SELECT * FROM dividend_history_cache WHERE market = ? "
                    f"AND symbol IN ({_placeholders(len(syms))}) "
                    f"ORDER BY symbol, end_date DESC, ex_date DESC"
                )
                return pd.read_sql_query(sql, conn, params=[market, *syms])
            return pd.read_sql_query(
                "SELECT * FROM dividend_history_cache WHERE market = ? ORDER BY symbol, end_date DESC",
                conn,
                params=[market],
            )

    # ---- financials_cache ----
    def upsert_financials(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        records = [
            (
                str(r["market"]),
                str(r["symbol"]).upper(),
                str(r["report_period"]),
                to_float(r.get("roe")),
                to_float(r.get("roic")),
                to_float(r.get("netprofit_yoy")),
                to_float(r.get("revenue_yoy")),
                to_float(r.get("revenue_cagr")),
                to_float(r.get("fcf_cagr")),
                to_float(r.get("debt_to_assets")),
                to_float(r.get("debt_to_equity")),
                to_float(r.get("eps")),
                to_float(r.get("ocfps")),
                to_float(r.get("free_cashflow")),
                to_float(r.get("operating_cashflow")),
                to_float(r.get("capex")),
                to_float(r.get("payout_ratio")),
                to_float(r.get("buyback_yield")),
                to_float(r.get("shareholder_yield")),
                r.get("updated_at") or now,
            )
            for r in rows
        ]
        sql = """
            INSERT INTO financials_cache
                (market, symbol, report_period, roe, roic, netprofit_yoy, revenue_yoy,
                 revenue_cagr, fcf_cagr, debt_to_assets, debt_to_equity, eps, ocfps,
                 free_cashflow, operating_cashflow, capex, payout_ratio,
                 buyback_yield, shareholder_yield, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market, symbol, report_period) DO UPDATE SET
                roe=COALESCE(excluded.roe, financials_cache.roe),
                roic=COALESCE(excluded.roic, financials_cache.roic),
                netprofit_yoy=COALESCE(excluded.netprofit_yoy, financials_cache.netprofit_yoy),
                revenue_yoy=COALESCE(excluded.revenue_yoy, financials_cache.revenue_yoy),
                revenue_cagr=COALESCE(excluded.revenue_cagr, financials_cache.revenue_cagr),
                fcf_cagr=COALESCE(excluded.fcf_cagr, financials_cache.fcf_cagr),
                debt_to_assets=COALESCE(excluded.debt_to_assets, financials_cache.debt_to_assets),
                debt_to_equity=COALESCE(excluded.debt_to_equity, financials_cache.debt_to_equity),
                eps=COALESCE(excluded.eps, financials_cache.eps),
                ocfps=COALESCE(excluded.ocfps, financials_cache.ocfps),
                free_cashflow=COALESCE(excluded.free_cashflow, financials_cache.free_cashflow),
                operating_cashflow=COALESCE(excluded.operating_cashflow, financials_cache.operating_cashflow),
                capex=COALESCE(excluded.capex, financials_cache.capex),
                payout_ratio=COALESCE(excluded.payout_ratio, financials_cache.payout_ratio),
                buyback_yield=COALESCE(excluded.buyback_yield, financials_cache.buyback_yield),
                shareholder_yield=COALESCE(excluded.shareholder_yield, financials_cache.shareholder_yield),
                updated_at=excluded.updated_at
        """
        with self.db.connection() as conn:
            conn.executemany(sql, records)
        return len(records)

    def get_financials(self, market: str, symbols: list[str] | None = None) -> pd.DataFrame:
        with self.db.connection() as conn:
            if symbols:
                syms = [s.upper() for s in symbols]
                sql = (
                    f"SELECT * FROM financials_cache WHERE market = ? "
                    f"AND symbol IN ({_placeholders(len(syms))}) "
                    f"ORDER BY symbol, report_period DESC"
                )
                return pd.read_sql_query(sql, conn, params=[market, *syms])
            return pd.read_sql_query(
                "SELECT * FROM financials_cache WHERE market = ? ORDER BY symbol, report_period DESC",
                conn,
                params=[market],
            )

    # ---- index_constituents_cache ----
    def replace_index_constituents(
        self, index_code: str, rows: list[dict[str, Any]]
    ) -> int:
        now = utc_now_iso()
        records = [
            (
                index_code,
                str(r["symbol"]).upper(),
                to_float(r.get("weight")),
                r.get("trade_date"),
                r.get("updated_at") or now,
            )
            for r in rows
        ]
        sql = """
            INSERT OR REPLACE INTO index_constituents_cache
                (index_code, symbol, weight, trade_date, updated_at)
            VALUES (?, ?, ?, ?, ?)
        """
        with self.db.connection() as conn:
            conn.execute(
                "DELETE FROM index_constituents_cache WHERE index_code = ?",
                (index_code,),
            )
            if records:
                conn.executemany(sql, records)
        return len(records)

    def get_index_constituents(self, index_code: str) -> list[str]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT symbol FROM index_constituents_cache WHERE index_code = ? ORDER BY symbol",
                (index_code,),
            ).fetchall()
        return [row["symbol"] for row in rows]

    def get_index_updated_at(self, index_code: str) -> str | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT MAX(updated_at) AS max_ts FROM index_constituents_cache WHERE index_code = ?",
                (index_code,),
            ).fetchone()
        return row["max_ts"] if row and row["max_ts"] else None

    # ---- fx_rates_cache ----
    def upsert_fx_rate(
        self, pair: str, rate: float, as_of_date: str, source: str = "yfinance"
    ) -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO fx_rates_cache (pair, rate, as_of_date, source, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(pair) DO UPDATE SET
                    rate=excluded.rate,
                    as_of_date=excluded.as_of_date,
                    source=excluded.source,
                    updated_at=excluded.updated_at
                """,
                (pair, float(rate), as_of_date, source, utc_now_iso()),
            )

    def get_fx_rate(self, pair: str) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM fx_rates_cache WHERE pair = ?", (pair,)
            ).fetchone()
        return dict(row) if row else None

    # ---- Freshness & Cache Inspection ----
    def get_stale_symbols(
        self,
        market: str,
        symbols: list[str],
        table: str,
        max_age_days: float,
    ) -> list[str]:
        """Return subset of symbols missing or older than max_age_days in the given table."""
        allowed_tables = {
            "stocks_meta",
            "market_quotes_cache",
            "dividend_history_cache",
            "financials_cache",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unsupported cache table: {table}")

        syms = [s.upper() for s in symbols]
        if not syms:
            return []

        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT symbol, MAX(updated_at) AS last_upd FROM {table} "
                f"WHERE market = ? AND symbol IN ({_placeholders(len(syms))}) GROUP BY symbol",
                [market, *syms],
            ).fetchall()
        fresh = {
            r["symbol"]
            for r in rows
            if r["last_upd"] and r["last_upd"] >= cutoff
        }
        return [s for s in syms if s not in fresh]

    def get_latest_updated_at(self, table: str, market: str | None = None) -> str | None:
        allowed_tables = {
            "stocks_meta",
            "market_quotes_cache",
            "dividend_history_cache",
            "financials_cache",
            "index_constituents_cache",
            "fx_rates_cache",
        }
        if table not in allowed_tables:
            raise ValueError(f"Unsupported cache table: {table}")
        with self.db.connection() as conn:
            if market is not None and table not in ("index_constituents_cache", "fx_rates_cache"):
                row = conn.execute(
                    f"SELECT MAX(updated_at) AS max_ts FROM {table} WHERE market = ?",
                    (market,),
                ).fetchone()
            else:
                row = conn.execute(
                    f"SELECT MAX(updated_at) AS max_ts FROM {table}"
                ).fetchone()
        return row["max_ts"] if row and row["max_ts"] else None

    def get_cache_stats(self) -> dict[str, Any]:
        stats: dict[str, Any] = {}
        with self.db.connection() as conn:
            for market in ("CN", "US"):
                meta_cnt = conn.execute(
                    "SELECT COUNT(*) FROM stocks_meta WHERE market = ?", (market,)
                ).fetchone()[0]
                quotes_cnt = conn.execute(
                    "SELECT COUNT(*) FROM market_quotes_cache WHERE market = ?", (market,)
                ).fetchone()[0]
                fin_cnt = conn.execute(
                    "SELECT COUNT(DISTINCT symbol) FROM financials_cache WHERE market = ?",
                    (market,),
                ).fetchone()[0]
                div_cnt = conn.execute(
                    "SELECT COUNT(DISTINCT symbol) FROM dividend_history_cache WHERE market = ?",
                    (market,),
                ).fetchone()[0]
                last_quote = conn.execute(
                    "SELECT MAX(updated_at) FROM market_quotes_cache WHERE market = ?",
                    (market,),
                ).fetchone()[0]
                last_fin = conn.execute(
                    "SELECT MAX(updated_at) FROM financials_cache WHERE market = ?",
                    (market,),
                ).fetchone()[0]
                stats[market] = {
                    "meta_count": meta_cnt,
                    "quotes_count": quotes_cnt,
                    "financials_symbols": fin_cnt,
                    "dividend_symbols": div_cnt,
                    "last_quote_update": last_quote,
                    "last_detail_update": last_fin,
                }
            holdings_cnt = conn.execute("SELECT COUNT(*) FROM portfolio_holdings").fetchone()[0]
            stats["holdings_count"] = holdings_cnt
        db_size_bytes = self.db.db_path.stat().st_size if self.db.db_path.exists() else 0
        stats["db_size_mb"] = round(db_size_bytes / (1024 * 1024), 2)
        return stats

    def clear_market_cache(self, market: str | None = None) -> None:
        with self.db.connection() as conn:
            tables = [
                "stocks_meta",
                "market_quotes_cache",
                "dividend_history_cache",
                "financials_cache",
            ]
            for tbl in tables:
                if market:
                    conn.execute(f"DELETE FROM {tbl} WHERE market = ?", (market,))
                else:
                    conn.execute(f"DELETE FROM {tbl}")
            if not market or market == "CN":
                conn.execute("DELETE FROM index_constituents_cache")


class PortfolioDAO:
    """DAO for user's personal dividend holdings."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_holdings(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM portfolio_holdings ORDER BY market ASC, symbol ASC, buy_date ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_holding(self, holding_id: int) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM portfolio_holdings WHERE id = ?", (holding_id,)
            ).fetchone()
        return dict(row) if row else None

    def add_holding(
        self,
        market: str,
        symbol: str,
        name: str,
        shares: float,
        avg_cost: float,
        buy_date: str,
        account_name: str = "",
        notes: str = "",
        us_tax_rate_override: float | None = None,
        asset_category: str | None = None,
    ) -> int:
        now = utc_now_iso()
        mkt = market.upper().strip()
        sym = symbol.upper().strip()
        cat = (asset_category or "").strip() or config.infer_default_asset_category(mkt, sym)
        with self.db.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO portfolio_holdings
                    (market, symbol, name, shares, avg_cost, buy_date, account_name,
                     notes, us_tax_rate_override, asset_category, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mkt,
                    sym,
                    name.strip() if name else sym,
                    float(shares),
                    float(avg_cost),
                    buy_date,
                    account_name.strip(),
                    notes.strip(),
                    to_float(us_tax_rate_override),
                    cat,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_holding(self, holding_id: int, **fields: Any) -> bool:
        allowed = {
            "market",
            "symbol",
            "name",
            "shares",
            "avg_cost",
            "buy_date",
            "account_name",
            "notes",
            "us_tax_rate_override",
            "asset_category",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return False
        if "market" in updates and updates["market"]:
            updates["market"] = str(updates["market"]).upper()
        if "symbol" in updates and updates["symbol"]:
            updates["symbol"] = str(updates["symbol"]).upper().strip()
        if "shares" in updates:
            updates["shares"] = float(updates["shares"])
        if "avg_cost" in updates:
            updates["avg_cost"] = float(updates["avg_cost"])
        if "us_tax_rate_override" in updates:
            updates["us_tax_rate_override"] = to_float(updates["us_tax_rate_override"])
        if "asset_category" in updates and updates["asset_category"] is not None:
            updates["asset_category"] = str(updates["asset_category"]).strip()
        updates["updated_at"] = utc_now_iso()

        set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
        params = list(updates.values()) + [holding_id]
        with self.db.connection() as conn:
            cur = conn.execute(
                f"UPDATE portfolio_holdings SET {set_clause} WHERE id = ?",
                params,
            )
        return cur.rowcount > 0

    def delete_holding(self, holding_id: int) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute(
                "DELETE FROM portfolio_holdings WHERE id = ?", (holding_id,)
            )
        return cur.rowcount > 0

    def bulk_add_holdings(self, records: list[dict[str, Any]]) -> list[int]:
        ids: list[int] = []
        for rec in records:
            ids.append(
                self.add_holding(
                    market=rec["market"],
                    symbol=rec["symbol"],
                    name=rec.get("name", rec["symbol"]),
                    shares=rec["shares"],
                    avg_cost=rec["avg_cost"],
                    buy_date=rec["buy_date"],
                    account_name=rec.get("account_name", ""),
                    notes=rec.get("notes", ""),
                    us_tax_rate_override=rec.get("us_tax_rate_override"),
                    asset_category=rec.get("asset_category"),
                )
            )
        return ids


class SettingsDAO:
    """DAO for JSON-serialized user rules, weights, custom tickers, and freedom settings."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return copy.deepcopy(default)
        try:
            return json.loads(row["value_json"])
        except json.JSONDecodeError:
            return copy.deepcopy(default)

    def set_setting(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json=excluded.value_json,
                    updated_at=excluded.updated_at
                """,
                (key, payload, utc_now_iso()),
            )

    def get_screener_config(self, market: str) -> dict[str, Any]:
        mkt = market.upper()
        default_cfg = config.DEFAULT_SCREENER_CONFIG.get(mkt, {})
        saved = self.get_setting(f"screener_config_{mkt}", {})
        return _deep_merge(default_cfg, saved if isinstance(saved, dict) else {})

    def save_screener_config(self, market: str, cfg: dict[str, Any]) -> None:
        self.set_setting(f"screener_config_{market.upper()}", cfg)

    def get_us_growth_config(self) -> dict[str, Any]:
        saved = self.get_setting("screener_config_US_GROWTH", {})
        return _deep_merge(config.DEFAULT_US_GROWTH_CONFIG, saved if isinstance(saved, dict) else {})

    def save_us_growth_config(self, cfg: dict[str, Any]) -> None:
        self.set_setting("screener_config_US_GROWTH", cfg)

    def get_score_weights(self) -> dict[str, float]:
        saved = self.get_setting("score_weights", {})
        return _deep_merge(config.DEFAULT_SCORE_WEIGHTS, saved if isinstance(saved, dict) else {})

    def save_score_weights(self, weights: dict[str, float]) -> None:
        self.set_setting("score_weights", weights)

    def get_freedom_settings(self) -> dict[str, Any]:
        saved = self.get_setting("freedom_settings", {})
        return _deep_merge(config.DEFAULT_FREEDOM_SETTINGS, saved if isinstance(saved, dict) else {})

    def save_freedom_settings(self, settings: dict[str, Any]) -> None:
        self.set_setting("freedom_settings", settings)

    def get_custom_tickers(self, market: str) -> list[str]:
        saved = self.get_setting(f"custom_tickers_{market.upper()}", [])
        return [str(x).upper().strip() for x in saved] if isinstance(saved, list) else []

    def add_custom_ticker(self, market: str, symbol: str) -> list[str]:
        sym = symbol.upper().strip()
        if not sym:
            return self.get_custom_tickers(market)
        tickers = self.get_custom_tickers(market)
        if sym not in tickers:
            tickers.append(sym)
            self.set_setting(f"custom_tickers_{market.upper()}", tickers)
        return tickers

    def remove_custom_ticker(self, market: str, symbol: str) -> list[str]:
        sym = symbol.upper().strip()
        tickers = [t for t in self.get_custom_tickers(market) if t != sym]
        self.set_setting(f"custom_tickers_{market.upper()}", tickers)
        return tickers
