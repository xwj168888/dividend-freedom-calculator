"""Core domain logic package (framework-agnostic)."""

from core.tax_engine import DividendTaxResult, TaxEngine
from core.screener import DividendScreener, ScreenerResult
from core.growth_screener import (
    ETFComparisonResult,
    GrowthScreenerResult,
    USGrowthScreener,
)
from core.portfolio_analytics import (
    DividendCalendarData,
    PortfolioAnalytics,
    PortfolioSummary,
)
from core.data_dictionary import MetricDoc, get_categories, search_metrics

__all__ = [
    "DividendTaxResult",
    "TaxEngine",
    "DividendScreener",
    "ScreenerResult",
    "ETFComparisonResult",
    "GrowthScreenerResult",
    "USGrowthScreener",
    "DividendCalendarData",
    "PortfolioAnalytics",
    "PortfolioSummary",
    "MetricDoc",
    "get_categories",
    "search_metrics",
]
