"""Dividend tax calculation engine for CN (tiered holding period) and US (withholding)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class DividendTaxResult:
    """Result of dividend tax calculation for a holding or cashflow."""

    gross_amount: float
    tax_rate: float
    tax_amount: float
    net_amount: float
    tax_tier_label: str
    holding_days: int | None = None
    days_to_next_tier: int = 0
    next_tier_rate: float | None = None


class TaxEngine:
    """Calculates dividend taxes under CN differentiated rules and US withholding rules."""

    @staticmethod
    def holding_days_from_buy_date(
        buy_date_str: str, as_of: date | None = None
    ) -> int:
        """Compute non-negative holding days from ISO date string (YYYY-MM-DD)."""
        ref_date = as_of or date.today()
        clean = str(buy_date_str).strip()[:10]
        try:
            buy_dt = datetime.strptime(clean, "%Y-%m-%d").date()
        except ValueError:
            try:
                buy_dt = datetime.strptime(clean, "%Y%m%d").date()
            except ValueError:
                return 0
        return max(0, (ref_date - buy_dt).days)

    @staticmethod
    def calculate_cn_tax_profile(
        holding_days: int,
    ) -> tuple[float, str, int, float | None]:
        """Return (tax_rate, tier_label, days_to_next_tier, next_tier_rate) for A-shares.

        CN Statutory Rule:
        - <= 30 days: 20%
        - 31 to 365 days: 10%
        - > 365 days: 0% (exempt)
        """
        days = max(0, int(holding_days))
        if days <= 30:
            return 0.20, "短期20% (≤1月)", 31 - days, 0.10
        if days <= 365:
            return 0.10, "中期10% (1月~1年)", 366 - days, 0.00
        return 0.00, "长期0%免税 (>1年)", 0, 0.00

    @staticmethod
    def calculate_us_tax_rate(
        default_rate: float = 0.10, override_rate: float | None = None
    ) -> float:
        """Return effective US withholding tax rate (clamped to [0, 0.5])."""
        rate = override_rate if override_rate is not None else default_rate
        return min(0.50, max(0.0, float(rate)))

    def calculate(
        self,
        market: str,
        gross_amount: float,
        holding_days: int | None = None,
        default_us_rate: float = 0.10,
        override_rate: float | None = None,
    ) -> DividendTaxResult:
        """Compute tax amount and net dividend for CN or US holding."""
        gross = max(0.0, float(gross_amount or 0.0))
        mkt = market.upper().strip()

        if mkt == "CN":
            days = max(0, int(holding_days or 0))
            rate, label, days_next, next_rate = self.calculate_cn_tax_profile(days)
            tax_amt = gross * rate
            return DividendTaxResult(
                gross_amount=gross,
                tax_rate=rate,
                tax_amount=tax_amt,
                net_amount=gross - tax_amt,
                tax_tier_label=label,
                holding_days=days,
                days_to_next_tier=days_next,
                next_tier_rate=next_rate,
            )

        # US (or other foreign market)
        rate = self.calculate_us_tax_rate(default_us_rate, override_rate)
        tax_amt = gross * rate
        label = f"美股预扣 {rate * 100:.0f}%"
        return DividendTaxResult(
            gross_amount=gross,
            tax_rate=rate,
            tax_amount=tax_amt,
            net_amount=gross - tax_amt,
            tax_tier_label=label,
            holding_days=holding_days,
            days_to_next_tier=0,
            next_tier_rate=None,
        )
