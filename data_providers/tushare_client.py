"""Tushare Pro data provider tailored for 2000-point accounts with rate limiting and SQLite caching."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import numpy as np
import pandas as pd
import tushare as ts

import config
from data_providers.rate_limiter import TokenBucketRateLimiter, retry_on_rate_limit
from db.dao import MarketDataDAO, SettingsDAO, to_float

logger = logging.getLogger(__name__)


def normalize_cn_symbol(code: str) -> str:
    """Normalize A-share ticker into Tushare ts_code format (e.g., 600900 -> 600900.SH)."""
    raw = str(code).upper().strip()
    if not raw:
        return ""
    if "." in raw:
        return raw
    if len(raw) == 6 and raw.isdigit():
        if raw.startswith(("6", "9")):
            return f"{raw}.SH"
        if raw.startswith(("0", "3", "2")):
            return f"{raw}.SZ"
        if raw.startswith(("4", "8")):
            return f"{raw}.BJ"
    return raw


class TushareClient:
    """Rate-limited, SQLite-cached Tushare client optimized for 2000-point quota."""

    def __init__(
        self,
        dao: MarketDataDAO,
        token: str | None = None,
        calls_per_minute: int | None = None,
        detail_calls_per_minute: int | None = None,
        settings_dao: SettingsDAO | None = None,
    ) -> None:
        self.dao = dao
        self.settings_dao = settings_dao or SettingsDAO(dao.db)
        self.token = (token if token is not None else config.TUSHARE_TOKEN).strip()
        if not self.token:
            raise ValueError("TUSHARE_TOKEN is not configured. Please set it in .env.")
        self.pro = ts.pro_api(self.token)

        cpm = calls_per_minute or config.TUSHARE_CALLS_PER_MINUTE
        dcpm = detail_calls_per_minute or config.TUSHARE_DETAIL_CALLS_PER_MINUTE
        self.general_limiter = TokenBucketRateLimiter(calls_per_minute=cpm, burst=5)
        self.detail_limiter = TokenBucketRateLimiter(calls_per_minute=dcpm, burst=4)

    @retry_on_rate_limit(max_retries=4, base_delay=2.0, quota_cooldown=20.0)
    def _call(self, api_name: str, limiter: TokenBucketRateLimiter, **kwargs: Any) -> pd.DataFrame:
        limiter.acquire()
        fn = getattr(self.pro, api_name)
        df = fn(**kwargs)
        if df is None:
            return pd.DataFrame()
        return df

    # ---- Trade Calendar & Metadata ----
    def get_latest_trade_date(self, force_refresh: bool = False) -> str:
        """Return latest open SSE trade_date (YYYYMMDD), cached for 6 hours."""
        cache_key = "cn_latest_trade_date"
        if not force_refresh:
            cached = self.settings_dao.get_setting(cache_key)
            if isinstance(cached, dict) and cached.get("trade_date") and cached.get("updated_at"):
                try:
                    upd = datetime.strptime(cached["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc
                    )
                    if datetime.now(timezone.utc) - upd <= timedelta(hours=6):
                        return str(cached["trade_date"])
                except Exception:
                    pass

        end_dt = datetime.now().strftime("%Y%m%d")
        start_dt = (datetime.now() - timedelta(days=30)).strftime("%Y%m%d")
        cal_df = self._call(
            "trade_cal",
            self.general_limiter,
            exchange="SSE",
            is_open="1",
            start_date=start_dt,
            end_date=end_dt,
        )
        if cal_df.empty:
            return end_dt
        cal_df = cal_df.sort_values("cal_date", ascending=True)
        # Check if daily_basic has today's data when running intraday; otherwise fallback to pretrade_date
        dates = cal_df["cal_date"].astype(str).tolist()
        latest = dates[-1]
        if latest == end_dt and len(dates) >= 2:
            # Verify whether latest date already has daily_basic published
            probe = self._call(
                "daily_basic",
                self.general_limiter,
                trade_date=latest,
                fields="ts_code,trade_date",
            )
            if probe.empty:
                latest = dates[-2]

        self.settings_dao.set_setting(
            cache_key,
            {
                "trade_date": latest,
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        return latest

    def sync_stock_basic(
        self,
        force_refresh: bool = False,
        cache_ttl_days: int = config.META_CACHE_TTL_DAYS,
    ) -> int:
        """Sync all listed A-shares metadata into stocks_meta."""
        if not force_refresh:
            last_upd = self.dao.get_latest_updated_at("stocks_meta", market="CN")
            existing = self.dao.get_stocks_meta("CN")
            if last_upd and len(existing) > 1000:
                try:
                    upd_dt = datetime.strptime(last_upd, "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc
                    )
                    if datetime.now(timezone.utc) - upd_dt <= timedelta(days=cache_ttl_days):
                        return len(existing)
                except Exception:
                    pass

        df = self._call(
            "stock_basic",
            self.general_limiter,
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,area,industry,market,list_date",
        )
        if df.empty:
            return 0
        rows = [
            {
                "market": "CN",
                "symbol": row["ts_code"],
                "name": row.get("name"),
                "industry": row.get("industry") or "其他",
                "sector": row.get("market") or "A股",
                "area": row.get("area"),
                "list_date": row.get("list_date"),
                "currency": "CNY",
                "is_etf": 0,
            }
            for _, row in df.iterrows()
        ]
        return self.dao.upsert_stocks_meta(rows)

    def sync_index_constituents(
        self,
        index_code: str,
        force_refresh: bool = False,
        cache_ttl_days: int = config.META_CACHE_TTL_DAYS,
    ) -> list[str]:
        """Sync constituents for an index (e.g., 000300.SH, 000922.CSI)."""
        if not force_refresh:
            last_upd = self.dao.get_index_updated_at(index_code)
            existing = self.dao.get_index_constituents(index_code)
            if last_upd and existing:
                try:
                    upd_dt = datetime.strptime(last_upd, "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc
                    )
                    if datetime.now(timezone.utc) - upd_dt <= timedelta(days=cache_ttl_days):
                        return existing
                except Exception:
                    pass

        end_dt = datetime.now().strftime("%Y%m%d")
        start_dt = (datetime.now() - timedelta(days=60)).strftime("%Y%m%d")
        try:
            df = self._call(
                "index_weight",
                self.general_limiter,
                index_code=index_code,
                start_date=start_dt,
                end_date=end_dt,
            )
            if not df.empty:
                latest_td = str(df["trade_date"].astype(str).max())
                latest_df = df[df["trade_date"].astype(str) == latest_td].drop_duplicates(
                    subset=["con_code"]
                )
                rows = [
                    {
                        "symbol": r["con_code"],
                        "weight": to_float(r.get("weight")),
                        "trade_date": str(r.get("trade_date")),
                    }
                    for _, r in latest_df.iterrows()
                ]
                self.dao.replace_index_constituents(index_code, rows)
                return [r["symbol"] for r in rows]
        except Exception as exc:
            logger.warning("Failed to fetch index_weight for %s: %s", index_code, exc)

        cached = self.dao.get_index_constituents(index_code)
        return cached

    def get_pool_symbols(
        self,
        pool_name: str = "hs300_csidiv",
        force_refresh: bool = False,
    ) -> list[str]:
        """Resolve CN scan universe: csidiv_only, hs300_csidiv, or all_a."""
        self.sync_stock_basic(force_refresh=force_refresh)
        custom = self.settings_dao.get_custom_tickers("CN")
        custom_norm = [normalize_cn_symbol(s) for s in custom if s]

        if pool_name == "all_a":
            meta_df = self.dao.get_stocks_meta("CN")
            syms = meta_df["symbol"].tolist() if not meta_df.empty else list(config.CN_FALLBACK_POOL)
            return list(dict.fromkeys(syms + custom_norm))

        symbols: list[str] = []
        if pool_name in ("csidiv_only", "hs300_csidiv"):
            symbols.extend(self.sync_index_constituents("000922.CSI", force_refresh=force_refresh))
        if pool_name == "hs300_csidiv":
            symbols.extend(self.sync_index_constituents("000300.SH", force_refresh=force_refresh))

        if not symbols:
            symbols = list(config.CN_FALLBACK_POOL)

        return list(dict.fromkeys(symbols + custom_norm))

    # ---- Batch Daily Quotes ----
    def sync_daily_basic_all(self, force_refresh: bool = False) -> int:
        """Fetch latest daily_basic for ALL A-shares in a single API call."""
        latest_td = self.get_latest_trade_date(force_refresh=force_refresh)
        if not force_refresh:
            existing_quotes = self.dao.get_market_quotes("CN")
            if not existing_quotes.empty and "trade_date" in existing_quotes.columns:
                max_cached_td = str(existing_quotes["trade_date"].dropna().max() or "")
                if max_cached_td >= latest_td and len(existing_quotes) > 1000:
                    return len(existing_quotes)

        df = self._call(
            "daily_basic",
            self.general_limiter,
            trade_date=latest_td,
            fields="ts_code,trade_date,close,pe_ttm,pb,dv_ttm,dv_ratio,total_mv",
        )
        if df.empty:
            return 0

        # Preserve previously computed annual_volatility
        existing_quotes = self.dao.get_market_quotes("CN")
        vol_map: dict[str, float | None] = {}
        if not existing_quotes.empty:
            for _, er in existing_quotes.iterrows():
                vol_val = to_float(er.get("annual_volatility"))
                if vol_val is not None:
                    vol_map[str(er["symbol"]).upper()] = vol_val

        rows: list[dict[str, Any]] = []
        for _, row in df.iterrows():
            sym = str(row["ts_code"]).upper()
            dv_ttm = to_float(row.get("dv_ttm"))
            if dv_ttm is None:
                dv_ttm = to_float(row.get("dv_ratio"))
            total_mv_wan = to_float(row.get("total_mv"))
            total_mv_cny = total_mv_wan * 10000.0 if total_mv_wan is not None else None
            rows.append(
                {
                    "market": "CN",
                    "symbol": sym,
                    "trade_date": str(row.get("trade_date") or latest_td),
                    "close_price": to_float(row.get("close")),
                    "pe_ttm": to_float(row.get("pe_ttm")),
                    "pb": to_float(row.get("pb")),
                    "dv_ttm": dv_ttm,
                    "total_mv": total_mv_cny,
                    "annual_volatility": vol_map.get(sym),
                }
            )
        return self.dao.upsert_market_quotes(rows)

    def pre_filter_all_a_symbols(self, screener_config: dict[str, Any]) -> list[str]:
        """Stage-1 coarse filter for All-A scan to avoid wasting detail API calls on non-dividend stocks."""
        meta_df = self.dao.get_stocks_meta("CN")
        quotes_df = self.dao.get_market_quotes("CN")
        if meta_df.empty or quotes_df.empty:
            return list(config.CN_FALLBACK_POOL)

        merged = meta_df.merge(quotes_df, on=["market", "symbol"], how="inner")
        if screener_config.get("exclude_st", True):
            merged = merged[~merged["name"].fillna("").str.contains("ST", case=False)]

        blacklist = set(screener_config.get("industry_blacklist") or [])
        if blacklist:
            merged = merged[~merged["industry"].fillna("").isin(blacklist)]

        whitelist = set(screener_config.get("industry_whitelist") or [])
        if whitelist:
            merged = merged[merged["industry"].fillna("").isin(whitelist)]

        min_yield = float(screener_config.get("min_dividend_yield", 3.5)) * 0.70
        min_mv_cny = float(screener_config.get("min_market_cap_yi", 100.0)) * 0.80 * 1e8
        max_pe = float(screener_config.get("max_pe_ttm", 25.0)) * 1.35

        merged = merged[
            (merged["dv_ttm"].fillna(0.0) >= min_yield)
            & (merged["total_mv"].fillna(0.0) >= min_mv_cny)
            & (merged["pe_ttm"].fillna(-1.0) > 0.0)
            & (merged["pe_ttm"].fillna(999.0) <= max_pe)
        ]

        custom = [normalize_cn_symbol(s) for s in self.settings_dao.get_custom_tickers("CN")]
        candidates = merged.sort_values("dv_ttm", ascending=False)["symbol"].tolist()
        return list(dict.fromkeys(candidates + [c for c in custom if c]))

    # ---- Per-Stock Detail Sync ----
    def _sync_one_dividend(self, ts_code: str) -> None:
        df = self._call("dividend", self.detail_limiter, ts_code=ts_code)
        if df.empty:
            self.dao.replace_dividend_history("CN", ts_code, [])
            return

        rows: list[dict[str, Any]] = []
        for _, r in df.iterrows():
            end_date = str(r.get("end_date") or "").strip()
            if not end_date:
                continue
            cash_div = to_float(r.get("cash_div_tax"))
            if cash_div is None:
                cash_div = to_float(r.get("cash_div"))
            if cash_div is None or cash_div <= 0:
                continue
            rows.append(
                {
                    "fiscal_year": end_date[:4],
                    "end_date": end_date,
                    "ann_date": str(r.get("ann_date") or ""),
                    "ex_date": str(r.get("ex_date") or ""),
                    "pay_date": str(r.get("pay_date") or ""),
                    "div_proc": str(r.get("div_proc") or ""),
                    "cash_div_pre_tax": cash_div,
                    "stk_div": to_float(r.get("stk_div"), 0.0),
                }
            )
        self.dao.replace_dividend_history("CN", ts_code, rows)

    def _sync_one_financials(self, ts_code: str) -> None:
        start_dt = f"{datetime.now().year - 5}0101"
        fi_df = self._call(
            "fina_indicator",
            self.detail_limiter,
            ts_code=ts_code,
            start_date=start_dt,
            fields=(
                "ts_code,end_date,roe,roe_waa,netprofit_yoy,or_yoy,"
                "debt_to_assets,debt_to_eqt,eps,ocfps,fcff"
            ),
        )
        bs_df = self._call(
            "balancesheet",
            self.detail_limiter,
            ts_code=ts_code,
            start_date=start_dt,
            fields="ts_code,end_date,total_assets,total_liab,st_borr,lt_borr",
        )
        cf_df = self._call(
            "cashflow",
            self.detail_limiter,
            ts_code=ts_code,
            start_date=start_dt,
            fields="ts_code,end_date,n_cashflow_act,c_pay_acq_const_fiolta,free_cashflow",
        )

        # Deduplicate per end_date (keep first/latest report row)
        def _index_by_period(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
            out: dict[str, dict[str, Any]] = {}
            if df.empty or "end_date" not in df.columns:
                return out
            for _, row in df.sort_values("end_date", ascending=False).iterrows():
                p = str(row["end_date"])
                if p and p not in out:
                    out[p] = row.to_dict()
            return out

        fi_map = _index_by_period(fi_df)
        bs_map = _index_by_period(bs_df)
        cf_map = _index_by_period(cf_df)

        all_periods = sorted(set(fi_map) | set(bs_map) | set(cf_map), reverse=True)
        # Keep annual reports (1231) plus the most recent reporting period
        selected_periods: list[str] = []
        for idx, period in enumerate(all_periods):
            if idx == 0 or period.endswith("1231"):
                selected_periods.append(period)
            if len(selected_periods) >= 7:
                break

        rows: list[dict[str, Any]] = []
        for period in selected_periods:
            fi = fi_map.get(period, {})
            bs = bs_map.get(period, {})
            cf = cf_map.get(period, {})

            roe = to_float(fi.get("roe")) or to_float(fi.get("roe_waa"))
            debt_to_assets = to_float(fi.get("debt_to_assets"))
            if debt_to_assets is None:
                ta = to_float(bs.get("total_assets"))
                tl = to_float(bs.get("total_liab"))
                if ta and ta > 0 and tl is not None:
                    debt_to_assets = (tl / ta) * 100.0

            debt_to_equity = to_float(fi.get("debt_to_eqt"))
            if debt_to_equity is not None:
                debt_to_equity = debt_to_equity * 100.0 if debt_to_equity < 10 else debt_to_equity

            ocf = to_float(cf.get("n_cashflow_act"))
            capex = to_float(cf.get("c_pay_acq_const_fiolta"))
            fcf = to_float(cf.get("free_cashflow"))
            if fcf is None:
                fcf = to_float(fi.get("fcff"))
            if fcf is None and ocf is not None:
                fcf = ocf - abs(capex or 0.0)

            rows.append(
                {
                    "market": "CN",
                    "symbol": ts_code,
                    "report_period": period,
                    "roe": roe,
                    "netprofit_yoy": to_float(fi.get("netprofit_yoy")),
                    "revenue_yoy": to_float(fi.get("or_yoy")),
                    "debt_to_assets": debt_to_assets,
                    "debt_to_equity": debt_to_equity,
                    "eps": to_float(fi.get("eps")),
                    "ocfps": to_float(fi.get("ocfps")),
                    "free_cashflow": fcf,
                    "operating_cashflow": ocf,
                    "capex": abs(capex) if capex is not None else None,
                    "payout_ratio": None,
                }
            )
        if rows:
            self.dao.upsert_financials(rows)

    def _sync_one_volatility(self, ts_code: str) -> None:
        end_dt = datetime.now().strftime("%Y%m%d")
        start_dt = (datetime.now() - timedelta(days=380)).strftime("%Y%m%d")
        df = self._call(
            "daily",
            self.detail_limiter,
            ts_code=ts_code,
            start_date=start_dt,
            end_date=end_dt,
            fields="ts_code,trade_date,close,pct_chg",
        )
        if df.empty or len(df) < 30:
            return
        df = df.sort_values("trade_date", ascending=True)
        closes = df["close"].dropna().astype(float)
        if len(closes) < 30:
            return
        returns = np.log(closes / closes.shift(1)).dropna()
        if returns.empty:
            return
        ann_vol = float(returns.std(ddof=1) * math.sqrt(252.0) * 100.0)
        self.dao.update_volatility("CN", ts_code, round(ann_vol, 2))

    def sync_stock_details(
        self,
        symbols: list[str],
        force_refresh: bool = False,
        cache_ttl_days: int = config.DETAIL_CACHE_TTL_DAYS,
        fetch_volatility: bool = True,
        progress_callback: Callable[[int, int, str, str], None] | None = None,
    ) -> dict[str, Any]:
        """Incrementally sync dividends, financials, and volatility for CN symbols."""
        norm_symbols = list(dict.fromkeys(normalize_cn_symbol(s) for s in symbols if s))
        if force_refresh:
            to_sync = norm_symbols
        else:
            stale_div = set(
                self.dao.get_stale_symbols("CN", norm_symbols, "dividend_history_cache", cache_ttl_days)
            )
            stale_fin = set(
                self.dao.get_stale_symbols("CN", norm_symbols, "financials_cache", cache_ttl_days)
            )
            to_sync = [s for s in norm_symbols if (s in stale_div or s in stale_fin)]

        total = len(to_sync)
        synced = 0
        errors: list[dict[str, str]] = []

        for idx, sym in enumerate(to_sync, start=1):
            if progress_callback:
                progress_callback(idx, total, sym, f"正在同步 A 股 {sym} ({idx}/{total})")
            try:
                self._sync_one_dividend(sym)
                self._sync_one_financials(sym)
                if fetch_volatility:
                    self._sync_one_volatility(sym)
                synced += 1
            except Exception as exc:
                logger.warning("Failed detail sync for CN %s: %s", sym, exc)
                errors.append({"symbol": sym, "error": str(exc)})

        return {
            "requested": len(norm_symbols),
            "stale": total,
            "synced": synced,
            "cached_skipped": len(norm_symbols) - total,
            "errors": errors,
        }

    def sync_single_stock(self, code: str, force_refresh: bool = True) -> str:
        """Normalize and fully sync a single CN stock (meta, quote, dividend, financials, vol)."""
        ts_code = normalize_cn_symbol(code)
        if not ts_code:
            raise ValueError("Invalid CN stock symbol")

        self.sync_stock_basic(force_refresh=False)
        self.sync_daily_basic_all(force_refresh=False)
        # If quote missing for this symbol, fetch individually
        q_df = self.dao.get_market_quotes("CN", [ts_code])
        if q_df.empty or force_refresh:
            latest_td = self.get_latest_trade_date(force_refresh=False)
            df = self._call(
                "daily_basic",
                self.general_limiter,
                ts_code=ts_code,
                start_date=(datetime.now() - timedelta(days=15)).strftime("%Y%m%d"),
                end_date=latest_td,
                fields="ts_code,trade_date,close,pe_ttm,pb,dv_ttm,dv_ratio,total_mv",
            )
            if not df.empty:
                row = df.sort_values("trade_date", ascending=False).iloc[0]
                dv_ttm = to_float(row.get("dv_ttm")) or to_float(row.get("dv_ratio"))
                mv_wan = to_float(row.get("total_mv"))
                self.dao.upsert_market_quotes(
                    [
                        {
                            "market": "CN",
                            "symbol": ts_code,
                            "trade_date": str(row.get("trade_date")),
                            "close_price": to_float(row.get("close")),
                            "pe_ttm": to_float(row.get("pe_ttm")),
                            "pb": to_float(row.get("pb")),
                            "dv_ttm": dv_ttm,
                            "total_mv": mv_wan * 10000.0 if mv_wan is not None else None,
                        }
                    ]
                )

        self.sync_stock_details([ts_code], force_refresh=force_refresh, fetch_volatility=True)
        return ts_code
