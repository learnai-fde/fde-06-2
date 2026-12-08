# fde-06-2: Business Impact, ROI & Total Cost of Ownership

Reference implementation for **FDE Module 06.2 (Business Impact, ROI & Total Cost of Ownership)**.

## What This Covers

- **Exact `Decimal` unit economics (`compute_monthly_economics`):** Computes adopted tickets, usable drafts, gross labor/rework savings, full recurring TCO, net benefit, ROI %, and payback month.
- **Downside sensitivity stress tests (`run_sensitivity_scenario`, `build_business_case_report`):** Evaluates resilience under lower adoption and higher inference cost multipliers.

## Setup & Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
cp .env.example .env
python -m pytest -v
