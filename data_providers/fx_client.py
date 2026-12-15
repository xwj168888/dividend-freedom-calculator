"""Foreign exchange client for USD/CNY live lookup with SQLite cache and fallback."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import yfinance as yf

import config
from data_providers.rate_limiter import retry_on_rate_limit
from db.dao import MarketDataDAO, to_float

logger = logging.getLogger(__name__)


class FXClient:
    """Fetches and caches USD/CNY exchange rate via yfinance (`CNY=X`)."""

    PAIR = "USD/CNY"
    YF_SYMBOL = "CNY=X"

    def __init__(self, dao: MarketDataDAO) -> None:
        self.dao = dao

    @retry_on_rate_limit(max_retries=3, base_delay=1.5, quota_cooldown=10.0)
    def _fetch_yf_fx(self) -> tuple[float, str]:
        ticker = yf.Ticker(self.YF_SYMBOL)
        hist = ticker.history(period="5d")
        if hist is not None and not hist.empty and "Close" in hist.columns:
            closes = hist["Close"].dropna()
            if not closes.empty:
                rate = to_float(closes.iloc[-1])
                if rate and 4.0 < rate < 15.0:
                    as_of = str(closes.index[-1])[:10]
                    return rate, as_of

        info = getattr(ticker, "info", None) or {}
        fallback_rate = to_float(
            info.get("regularMarketPrice") or info.get("previousClose") or info.get("bid")
        )
        if fallback_rate and 4.0 < fallback_rate < 15.0:
            return fallback_rate, datetime.now().strftime("%Y-%m-%d")

        raise ValueError("Unable to extract valid USD/CNY rate from yfinance")

    def get_usd_cny_rate(
        self,
        force_refresh: bool = False,
        ttl_hours: float = config.FX_CACHE_TTL_HOURS,
    ) -> dict[str, Any]:
        """Return dict with keys: rate, as_of_date, source, updated_at, from_cache, is_fallback."""
        cached = self.dao.get_fx_rate(self.PAIR)
        if cached and not force_refresh:
            try:
                upd_dt = datetime.strptime(cached["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=timezone.utc
                )
                if datetime.now(timezone.utc) - upd_dt <= timedelta(hours=ttl_hours):
                    return {
                        "pair": self.PAIR,
                        "rate": float(cached["rate"]),
                        "as_of_date": cached.get("as_of_date") or "",
                        "source": cached.get("source") or "cache",
                        "updated_at": cached["updated_at"],
                        "from_cache": True,
                        "is_fallback": False,
                    }
            except Exception:
                pass

        try:
            rate, as_of_date = self._fetch_yf_fx()
            self.dao.upsert_fx_rate(self.PAIR, rate, as_of_date, source="yfinance(CNY=X)")
            fresh = self.dao.get_fx_rate(self.PAIR) or {}
            return {
                "pair": self.PAIR,
                "rate": float(rate),
                "as_of_date": as_of_date,
                "source": "yfinance(CNY=X)",
                "updated_at": fresh.get("updated_at", ""),
                "from_cache": False,
                "is_fallback": False,
            }
        except Exception as exc:
            logger.warning("FX live fetch failed (%s). Using cached/fallback rate.", exc)
            if cached:
                return {
                    "pair": self.PAIR,
                    "rate": float(cached["rate"]),
                    "as_of_date": cached.get("as_of_date") or "",
                    "source": f"{cached.get('source', 'cache')} (离线缓存)",
                    "updated_at": cached.get("updated_at", ""),
                    "from_cache": True,
                    "is_fallback": True,
                }
            return {
                "pair": self.PAIR,
                "rate": config.DEFAULT_USD_CNY_FALLBACK,
                "as_of_date": datetime.now().strftime("%Y-%m-%d"),
                "source": "默认兜底汇率",
                "updated_at": "",
                "from_cache": False,
                "is_fallback": True,
            }
