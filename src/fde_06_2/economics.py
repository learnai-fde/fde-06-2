"""Exact Decimal unit economics, TCO, ROI, payback, and sensitivity evaluators."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from fde_06_2.schemas import (
    BusinessCaseReport,
    MonthlyEconomicsSummary,
    PilotEconomicsInput,
    SensitivityScenario,
)

CENT = Decimal("0.01")
SIXTY = Decimal("60")
HUNDRED = Decimal("100")
ZERO = Decimal("0")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def compute_monthly_economics(inputs: PilotEconomicsInput) -> MonthlyEconomicsSummary:
    """Calculate economics; only usable drafts save labor, but all adopted runs cost money."""
    if not isinstance(inputs, PilotEconomicsInput):
        raise TypeError("inputs must be a PilotEconomicsInput instance")
    volume = Decimal(inputs.monthly_ticket_volume)
    # Retain fractional ticket counts at full Decimal precision for calculations.
    # Round only the displayed ticket-count fields at the output boundary.
    adopted_exact = volume * inputs.adoption_rate
    usable_exact = adopted_exact * inputs.usable_draft_rate
    minutes_saved = inputs.baseline_minutes_per_ticket - inputs.assisted_minutes_per_ticket
    labor_value = (minutes_saved / SIXTY) * inputs.operator_hourly_cost_usd
    value_per_usable = labor_value + inputs.avoided_rework_usd_per_usable_ticket
    gross = _q2(usable_exact * value_per_usable)
    inference = adopted_exact * inputs.inference_cost_usd_per_adopted_ticket
    recurring = _q2(
        inference
        + inputs.monthly_infra_and_observability_usd
        + inputs.monthly_maintenance_usd
    )
    net_monthly = _q2(gross - recurring)
    horizon = inputs.horizon_months
    upfront = _q2(inputs.upfront_implementation_usd)
    total_tco = _q2(upfront + recurring * horizon)
    horizon_net = _q2(gross * horizon - total_tco)
    # ROI is undefined when the modeled business case has zero total cost.
    roi = None if total_tco == ZERO else _q2(horizon_net / total_tco * HUNDRED)

    payback = None
    if upfront == ZERO and net_monthly >= ZERO:
        payback = 1
    elif net_monthly > ZERO:
        recovery_month = (upfront / net_monthly).to_integral_value(rounding="ROUND_CEILING")
        if recovery_month <= horizon:
            payback = int(recovery_month)

    return MonthlyEconomicsSummary(
        adopted_tickets_per_month=_q2(adopted_exact),
        usable_tickets_per_month=_q2(usable_exact),
        monthly_gross_savings_usd=gross,
        monthly_recurring_tco_usd=recurring,
        monthly_net_benefit_usd=net_monthly,
        horizon_months=horizon,
        upfront_implementation_usd=upfront,
        horizon_total_tco_usd=total_tco,
        horizon_net_benefit_usd=horizon_net,
        roi_percent=roi,
        payback_month=payback,
    )


def run_sensitivity_scenario(
    inputs: PilotEconomicsInput, scenario: SensitivityScenario
) -> MonthlyEconomicsSummary:
    """Recompute economics under adjusted adoption and inference-cost multipliers."""
    if not isinstance(inputs, PilotEconomicsInput):
        raise TypeError("inputs must be a PilotEconomicsInput instance")
    if not isinstance(scenario, SensitivityScenario):
        raise TypeError("scenario must be a SensitivityScenario instance")
    adjusted_adoption = min(Decimal("1"), inputs.adoption_rate * scenario.adoption_multiplier)
    adjusted_inference = (
        inputs.inference_cost_usd_per_adopted_ticket * scenario.inference_cost_multiplier
    )
    stressed = inputs.model_copy(
        update={
            "adoption_rate": adjusted_adoption,
            "inference_cost_usd_per_adopted_ticket": adjusted_inference,
        }
    )
    return compute_monthly_economics(stressed)


def build_business_case_report(
    inputs: PilotEconomicsInput, scenarios: list[SensitivityScenario] | None = None
) -> BusinessCaseReport:
    """Build baseline and uniquely named deterministic sensitivity scenarios."""
    if not isinstance(inputs, PilotEconomicsInput):
        raise TypeError("inputs must be a PilotEconomicsInput instance")
    if scenarios is not None:
        if not isinstance(scenarios, list):
            raise TypeError("scenarios must be a list of SensitivityScenario instances or None")
        if any(not isinstance(item, SensitivityScenario) for item in scenarios):
            raise TypeError("every scenarios item must be a SensitivityScenario instance")
    baseline = compute_monthly_economics(inputs)
    scenario_list = (
        scenarios
        if scenarios is not None
        else [
            SensitivityScenario(
                scenario_name="low_adoption_minus_25pct",
                adoption_multiplier=Decimal("0.75"),
            ),
            SensitivityScenario(
                scenario_name="inference_cost_plus_50pct",
                inference_cost_multiplier=Decimal("1.50"),
            ),
        ]
    )
    names = [item.scenario_name for item in scenario_list]
    if len(names) != len(set(names)):
        raise ValueError("scenario_name values must be unique")
    evaluated = {
        item.scenario_name: run_sensitivity_scenario(inputs, item) for item in scenario_list
    }
    viable = baseline.horizon_net_benefit_usd > ZERO and baseline.payback_month is not None
    return BusinessCaseReport(
        program_name=inputs.program_name,
        baseline=baseline,
        scenarios=evaluated,
        economically_viable=viable,
    )
