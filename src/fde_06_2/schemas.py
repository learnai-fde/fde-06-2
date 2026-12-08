"""Strict Pydantic v2 schemas for ROI, TCO, and sensitivity analysis."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ZERO = Decimal("0")
ONE = Decimal("1")
CENT = Decimal("0.01")


def _finite_non_negative(value: Decimal, field_name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{field_name} must be a finite Decimal")
    if value < ZERO:
        raise ValueError(f"{field_name} must be non-negative")
    return value


def _rate(value: Decimal, field_name: str) -> Decimal:
    value = _finite_non_negative(value, field_name)
    if value > ONE:
        raise ValueError(f"{field_name} must be between 0 and 1")
    return value


def _non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    return cleaned


class PilotEconomicsInput(BaseModel):
    """Input assumptions for a constant-run-rate business case."""

    model_config = ConfigDict(extra="forbid", strict=True)

    program_name: str = Field(min_length=1)
    monthly_ticket_volume: int
    adoption_rate: Decimal
    usable_draft_rate: Decimal
    baseline_minutes_per_ticket: Decimal
    assisted_minutes_per_ticket: Decimal
    operator_hourly_cost_usd: Decimal
    avoided_rework_usd_per_usable_ticket: Decimal = ZERO
    inference_cost_usd_per_adopted_ticket: Decimal
    monthly_infra_and_observability_usd: Decimal
    monthly_maintenance_usd: Decimal
    upfront_implementation_usd: Decimal
    horizon_months: int = 12

    @field_validator("program_name")
    @classmethod
    def validate_program_name(cls, value: str) -> str:
        return _non_blank(value, "program_name")

    @field_validator("monthly_ticket_volume", "horizon_months")
    @classmethod
    def validate_positive_ints(cls, value: int, info) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{info.field_name} must be a positive integer")
        return value

    @field_validator("adoption_rate", "usable_draft_rate")
    @classmethod
    def validate_rates(cls, value: Decimal, info) -> Decimal:
        return _rate(value, info.field_name)

    @field_validator(
        "baseline_minutes_per_ticket",
        "assisted_minutes_per_ticket",
        "operator_hourly_cost_usd",
        "avoided_rework_usd_per_usable_ticket",
        "inference_cost_usd_per_adopted_ticket",
        "monthly_infra_and_observability_usd",
        "monthly_maintenance_usd",
        "upfront_implementation_usd",
    )
    @classmethod
    def validate_amounts(cls, value: Decimal, info) -> Decimal:
        return _finite_non_negative(value, info.field_name)

    @model_validator(mode="after")
    def validate_time_savings(self):
        if self.assisted_minutes_per_ticket > self.baseline_minutes_per_ticket:
            raise ValueError(
                "assisted_minutes_per_ticket cannot exceed baseline_minutes_per_ticket"
            )
        return self


class MonthlyEconomicsSummary(BaseModel):
    """Rounded financial outputs plus assumptions needed to validate identities."""

    model_config = ConfigDict(extra="forbid", strict=True)

    adopted_tickets_per_month: Decimal
    usable_tickets_per_month: Decimal
    monthly_gross_savings_usd: Decimal
    monthly_recurring_tco_usd: Decimal
    monthly_net_benefit_usd: Decimal
    horizon_months: int
    upfront_implementation_usd: Decimal
    horizon_total_tco_usd: Decimal
    horizon_net_benefit_usd: Decimal
    roi_percent: Decimal | None = None
    payback_month: int | None = None

    @model_validator(mode="after")
    def validate_summary_invariants(self):
        decimal_fields = (
            "adopted_tickets_per_month",
            "usable_tickets_per_month",
            "monthly_gross_savings_usd",
            "monthly_recurring_tco_usd",
            "monthly_net_benefit_usd",
            "upfront_implementation_usd",
            "horizon_total_tco_usd",
            "horizon_net_benefit_usd",
            "roi_percent",
        )
        for name in decimal_fields:
            value = getattr(self, name)
            if name == "roi_percent" and value is None:
                continue
            if not isinstance(value, Decimal) or not value.is_finite():
                raise ValueError(f"{name} must be a finite Decimal")
        for name in (
            "adopted_tickets_per_month",
            "usable_tickets_per_month",
            "monthly_gross_savings_usd",
            "monthly_recurring_tco_usd",
            "upfront_implementation_usd",
            "horizon_total_tco_usd",
        ):
            if getattr(self, name) < ZERO:
                raise ValueError(f"{name} must be non-negative")
        if (
            isinstance(self.horizon_months, bool)
            or not isinstance(self.horizon_months, int)
            or self.horizon_months < 1
        ):
            raise ValueError("horizon_months must be a positive integer")
        if self.usable_tickets_per_month > self.adopted_tickets_per_month:
            raise ValueError("usable tickets cannot exceed adopted tickets")
        expected_monthly_net = self.monthly_gross_savings_usd - self.monthly_recurring_tco_usd
        if self.monthly_net_benefit_usd != expected_monthly_net:
            raise ValueError("monthly_net_benefit_usd must equal gross savings minus recurring TCO")
        expected_tco = (
            self.upfront_implementation_usd + self.monthly_recurring_tco_usd * self.horizon_months
        )
        if self.horizon_total_tco_usd != expected_tco:
            raise ValueError(
                "horizon_total_tco_usd does not reconcile to upfront plus recurring TCO"
            )
        expected_net = self.monthly_gross_savings_usd * self.horizon_months - expected_tco
        if self.horizon_net_benefit_usd != expected_net:
            raise ValueError(
                "horizon_net_benefit_usd does not reconcile to horizon savings and TCO"
            )
        expected_roi = (
            None
            if expected_tco == ZERO
            else (expected_net / expected_tco * Decimal("100")).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
        )
        if self.roi_percent != expected_roi:
            raise ValueError(
                "roi_percent must be None when total TCO is zero; otherwise it must reconcile to net benefit divided by TCO"
            )
        if self.payback_month is not None:
            if (
                isinstance(self.payback_month, bool)
                or not isinstance(self.payback_month, int)
                or not 1 <= self.payback_month <= self.horizon_months
            ):
                raise ValueError("payback_month must be within the modeled horizon")
            if self.upfront_implementation_usd == ZERO:
                if self.payback_month != 1 or self.monthly_net_benefit_usd < ZERO:
                    raise ValueError(
                        "zero-upfront payback must be month 1 when monthly net benefit is non-negative"
                    )
                return self
            if self.monthly_net_benefit_usd <= ZERO:
                raise ValueError(
                    "payback_month requires positive monthly net benefit when upfront cost is positive"
                )
            if self.monthly_net_benefit_usd * self.payback_month < self.upfront_implementation_usd:
                raise ValueError("payback_month occurs before upfront cost is recovered")
            if (
                self.payback_month > 1
                and self.monthly_net_benefit_usd * (self.payback_month - 1)
                >= self.upfront_implementation_usd
            ):
                raise ValueError("payback_month is later than the first recovery month")
        elif self.upfront_implementation_usd == ZERO and self.monthly_net_benefit_usd >= ZERO:
            raise ValueError(
                "zero-upfront case with non-negative monthly benefit has immediate payback"
            )
        elif (
            self.monthly_net_benefit_usd > ZERO
            and self.monthly_net_benefit_usd * self.horizon_months
            >= self.upfront_implementation_usd
        ):
            raise ValueError(
                "payback_month is missing even though recovery occurs within the horizon"
            )
        return self


class SensitivityScenario(BaseModel):
    """Deterministic multipliers; values are assumptions, not probabilities."""

    model_config = ConfigDict(extra="forbid", strict=True)

    scenario_name: str = Field(min_length=1)
    adoption_multiplier: Decimal = Decimal("1.0")
    inference_cost_multiplier: Decimal = Decimal("1.0")

    @field_validator("scenario_name")
    @classmethod
    def validate_scenario_name(cls, value: str) -> str:
        return _non_blank(value, "scenario_name")

    @field_validator("adoption_multiplier", "inference_cost_multiplier")
    @classmethod
    def validate_multipliers(cls, value: Decimal, info) -> Decimal:
        return _finite_non_negative(value, info.field_name)


class BusinessCaseReport(BaseModel):
    """Executive report whose viability flag must agree with baseline economics."""

    model_config = ConfigDict(extra="forbid", strict=True)

    program_name: str = Field(min_length=1)
    baseline: MonthlyEconomicsSummary
    scenarios: dict[str, MonthlyEconomicsSummary] = Field(default_factory=dict)
    economically_viable: bool

    @field_validator("program_name")
    @classmethod
    def validate_program_name(cls, value: str) -> str:
        return _non_blank(value, "program_name")

    @model_validator(mode="after")
    def validate_report_consistency(self):
        if self.economically_viable != (
            self.baseline.horizon_net_benefit_usd > ZERO
            and self.baseline.payback_month is not None
        ):
            raise ValueError(
                "economically_viable must agree with baseline net benefit and payback"
            )
        if any(
            not isinstance(key, str) or not key.strip() or key != key.strip()
            for key in self.scenarios
        ):
            raise ValueError("scenario keys must be non-blank, trimmed strings")
        return self
