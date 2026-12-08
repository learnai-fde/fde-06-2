"""Regression tests for Decimal ROI, TCO, payback, and sensitivity behavior."""
from decimal import Decimal

from pydantic import ValidationError
import pytest

from fde_06_2.economics import (
    build_business_case_report,
    compute_monthly_economics,
    run_sensitivity_scenario,
)
from fde_06_2.schemas import (
    BusinessCaseReport,
    MonthlyEconomicsSummary,
    PilotEconomicsInput,
    SensitivityScenario,
)


def _northwind_inputs(**overrides):
    data = dict(
        program_name="Northwind Triage Copilot",
        monthly_ticket_volume=12000,
        adoption_rate=Decimal("0.80"),
        usable_draft_rate=Decimal("0.85"),
        baseline_minutes_per_ticket=Decimal("8.0"),
        assisted_minutes_per_ticket=Decimal("3.0"),
        operator_hourly_cost_usd=Decimal("36.00"),
        avoided_rework_usd_per_usable_ticket=Decimal("0.50"),
        inference_cost_usd_per_adopted_ticket=Decimal("0.04"),
        monthly_infra_and_observability_usd=Decimal("1800.00"),
        monthly_maintenance_usd=Decimal("3200.00"),
        upfront_implementation_usd=Decimal("45000.00"),
        horizon_months=12,
    )
    data.update(overrides)
    return PilotEconomicsInput(**data)


def test_northwind_baseline_reconciles():
    report = build_business_case_report(_northwind_inputs())
    b = report.baseline
    assert b.adopted_tickets_per_month == Decimal("9600.00")
    assert b.usable_tickets_per_month == Decimal("8160.00")
    assert b.monthly_gross_savings_usd == Decimal("28560.00")
    assert b.monthly_recurring_tco_usd == Decimal("5384.00")
    assert b.monthly_net_benefit_usd == Decimal("23176.00")
    assert b.horizon_total_tco_usd == Decimal("109608.00")
    assert b.horizon_net_benefit_usd == Decimal("233112.00")
    assert b.roi_percent == Decimal("212.68")
    assert b.payback_month == 2
    assert report.economically_viable is True


def test_unusable_drafts_earn_no_savings_but_adopted_runs_cost_inference():
    b = compute_monthly_economics(_northwind_inputs(usable_draft_rate=Decimal("0")))
    assert b.monthly_gross_savings_usd == Decimal("0.00")
    assert b.monthly_recurring_tco_usd == Decimal("5384.00")


def test_zero_total_tco_reports_roi_as_undefined():
    b = compute_monthly_economics(
        _northwind_inputs(
            adoption_rate=Decimal("0"),
            monthly_infra_and_observability_usd=Decimal("0"),
            monthly_maintenance_usd=Decimal("0"),
            upfront_implementation_usd=Decimal("0"),
        )
    )
    assert b.horizon_total_tco_usd == Decimal("0.00")
    assert b.roi_percent is None


def test_fractional_ticket_counts_are_not_rounded_before_cost_calculation():
    b = compute_monthly_economics(
        _northwind_inputs(
            monthly_ticket_volume=1,
            adoption_rate=Decimal("0.555"),
            usable_draft_rate=Decimal("0.555"),
            inference_cost_usd_per_adopted_ticket=Decimal("1.00"),
            monthly_infra_and_observability_usd=Decimal("0"),
            monthly_maintenance_usd=Decimal("0"),
            upfront_implementation_usd=Decimal("0"),
        )
    )
    assert b.monthly_recurring_tco_usd == Decimal("0.56")
    assert b.adopted_tickets_per_month == Decimal("0.56")
    assert b.usable_tickets_per_month == Decimal("0.31")


def test_zero_adoption_still_includes_fixed_recurring_costs():
    b = compute_monthly_economics(_northwind_inputs(adoption_rate=Decimal("0")))
    assert b.adopted_tickets_per_month == Decimal("0.00")
    assert b.monthly_recurring_tco_usd == Decimal("5000.00")
    assert b.monthly_net_benefit_usd == Decimal("-5000.00")
    assert b.payback_month is None


def test_no_payback_when_cost_not_recovered_within_horizon():
    b = compute_monthly_economics(
        _northwind_inputs(
            monthly_ticket_volume=500, upfront_implementation_usd=Decimal("150000")
        )
    )
    assert b.payback_month is None
    assert b.horizon_net_benefit_usd < 0


def test_zero_upfront_cost_has_immediate_payback():
    b = compute_monthly_economics(_northwind_inputs(upfront_implementation_usd=Decimal("0")))
    assert b.payback_month == 1


def test_strict_schema_rejects_float_rate():
    with pytest.raises(ValidationError):
        _northwind_inputs(adoption_rate=0.8)


def test_rejects_assisted_time_above_baseline():
    with pytest.raises(ValidationError, match="assisted_minutes_per_ticket"):
        _northwind_inputs(
            baseline_minutes_per_ticket=Decimal("4"),
            assisted_minutes_per_ticket=Decimal("5"),
        )


def test_rejects_negative_sensitivity_multiplier():
    with pytest.raises(ValidationError):
        SensitivityScenario(scenario_name="bad", adoption_multiplier=Decimal("-0.1"))


def test_rejects_duplicate_scenario_names():
    scenarios = [
        SensitivityScenario(scenario_name="stress"),
        SensitivityScenario(scenario_name="stress"),
    ]
    with pytest.raises(ValueError, match="unique"):
        build_business_case_report(_northwind_inputs(), scenarios)


def test_empty_scenario_list_is_respected():
    assert build_business_case_report(_northwind_inputs(), []).scenarios == {}


def test_summary_rejects_monthly_net_mismatch():
    with pytest.raises(ValidationError, match="monthly_net_benefit"):
        MonthlyEconomicsSummary(
            adopted_tickets_per_month=Decimal("10"),
            usable_tickets_per_month=Decimal("8"),
            monthly_gross_savings_usd=Decimal("100"),
            monthly_recurring_tco_usd=Decimal("20"),
            monthly_net_benefit_usd=Decimal("90"),
            horizon_months=12,
            upfront_implementation_usd=Decimal("0"),
            horizon_total_tco_usd=Decimal("240"),
            horizon_net_benefit_usd=Decimal("960"),
            roi_percent=Decimal("400"),
            payback_month=1,
        )


def test_summary_rejects_inconsistent_horizon_tco():
    b = compute_monthly_economics(_northwind_inputs()).model_dump()
    b["horizon_total_tco_usd"] = Decimal("1.00")
    with pytest.raises(ValidationError, match="horizon_total_tco"):
        MonthlyEconomicsSummary(**b)


def test_summary_rejects_inconsistent_roi():
    b = compute_monthly_economics(_northwind_inputs()).model_dump()
    b["roi_percent"] = Decimal("999.00")
    with pytest.raises(ValidationError, match="roi_percent"):
        MonthlyEconomicsSummary(**b)


def test_summary_rejects_impossible_payback_month():
    b = compute_monthly_economics(_northwind_inputs()).model_dump()
    b["payback_month"] = 1
    with pytest.raises(ValidationError, match="before upfront cost"):
        MonthlyEconomicsSummary(**b)


def test_report_viability_must_match_baseline():
    baseline = compute_monthly_economics(_northwind_inputs())
    with pytest.raises(ValidationError, match="economically_viable"):
        BusinessCaseReport(
            program_name="Northwind",
            baseline=baseline,
            scenarios={},
            economically_viable=False,
        )


def test_scenario_names_are_trimmed_and_blank_rejected():
    assert SensitivityScenario(scenario_name="  downside  ").scenario_name == "downside"
    with pytest.raises(ValidationError):
        SensitivityScenario(scenario_name="   ")


def test_zero_upfront_and_zero_monthly_net_benefit_is_valid_payback():
    b = compute_monthly_economics(
        _northwind_inputs(
            monthly_ticket_volume=1,
            adoption_rate=Decimal("0"),
            monthly_infra_and_observability_usd=Decimal("0"),
            monthly_maintenance_usd=Decimal("0"),
            upfront_implementation_usd=Decimal("0"),
        )
    )
    assert b.monthly_net_benefit_usd == Decimal("0.00")
    assert b.payback_month == 1


def test_rejects_report_scenario_keys_with_surrounding_whitespace():
    baseline = compute_monthly_economics(_northwind_inputs())
    with pytest.raises(ValidationError, match="trimmed"):
        BusinessCaseReport(
            program_name="Northwind",
            baseline=baseline,
            scenarios={" downside ": baseline},
            economically_viable=True,
        )


def test_monthly_calculator_rejects_wrong_input_type():
    with pytest.raises(TypeError, match="PilotEconomicsInput"):
        compute_monthly_economics({"monthly_ticket_volume": 100})


def test_sensitivity_adoption_multiplier_is_capped_at_full_adoption():
    scenario = SensitivityScenario(
        scenario_name="above_full_adoption",
        adoption_multiplier=Decimal("2.0"),
    )
    result = run_sensitivity_scenario(_northwind_inputs(), scenario)
    assert result.adopted_tickets_per_month == Decimal("12000.00")


def test_sensitivity_inference_multiplier_changes_run_cost_only():
    baseline = compute_monthly_economics(_northwind_inputs())
    stressed = run_sensitivity_scenario(
        _northwind_inputs(),
        SensitivityScenario(
            scenario_name="higher_inference",
            inference_cost_multiplier=Decimal("1.5"),
        ),
    )
    assert stressed.adopted_tickets_per_month == baseline.adopted_tickets_per_month
    assert stressed.monthly_recurring_tco_usd > baseline.monthly_recurring_tco_usd
    assert stressed.monthly_gross_savings_usd == baseline.monthly_gross_savings_usd


def test_sensitivity_runner_rejects_wrong_scenario_type():
    with pytest.raises(TypeError, match="SensitivityScenario"):
        run_sensitivity_scenario(_northwind_inputs(), {"scenario_name": "bad"})


def test_report_builder_rejects_non_list_scenarios():
    with pytest.raises(TypeError, match="must be a list"):
        build_business_case_report(_northwind_inputs(), ())


def test_report_builder_rejects_invalid_scenario_items():
    with pytest.raises(TypeError, match="every scenarios item"):
        build_business_case_report(_northwind_inputs(), [None])
