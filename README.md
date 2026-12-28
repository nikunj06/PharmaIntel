# PharmaIntel

Predictive inventory and procurement optimisation for retail pharmacies: a
decision-support layer beside existing pharmacy software. It never places orders.

**All results are from synthetic data. They are not real pharmacy savings.**

## Features
Batch-level FEFO inventory, expiry projection, forecasting comparison,
budget-capped two-stage integer optimisation, a three-strategy simulation,
CSV import and a Streamlit dashboard.

## Architecture
```mermaid
flowchart LR
  D[Synthetic data or CSV] --> V[Validation] --> S[(SQLite)]
  S --> I[Inventory and expiry]
  S --> F[Forecasting] --> O[MILP optimiser]
  I --> UI[Dashboard]
  O --> UI
  O --> E[Simulation and KPIs] --> UI
  X[(Latent demand, separate DB)] --> E
```

## Run (Windows PowerShell, Python 3.13)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m scripts.generate_demo_data dev --reset
python -m scripts.run_evaluation
python -m pytest -q
python -m streamlit run app.py
```

## Method
- Forecasts: naive, 7- and 30-day averages, exponential smoothing and gradient
  boosting, selected on a chronological validation window. The 30-day average
  won at 1-3 day horizons.
- Optimiser: first minimise essential-stock shortfall, then maximise expected
  margin less carrying and expiry cost, within the daily cap.
- Baselines: min-max with about a week's lot, and daily order-up-to from the
  30-day average. All three share starting stock, demand and budget rules.
- Success rule, declared beforehand: fill rate within 0.5 points of a baseline,
  with less inventory or less expiry loss.

## Preliminary results (30 products, 60 days, development seed, normal scenario)
These are development results, not a final evaluation.

| Strategy | Avg inventory | Fill rate | Essential fill |
|---|---|---|---|
| Min-stock | ₹12,715 | 91.2% | 91.9% |
| Average demand | ₹6,934 | 90.8% | 89.5% |
| PharmaIntel | ₹5,937 | 90.9% | 94.4% |

PharmaIntel met the target against min-stock in four of five scenarios and
against average demand in three. It met neither under the tight budget.

## Limitations and next steps
One stakeholder interview, no real records, one seed, small scale. The full
500-product evaluation has not been run. Uploads exclude outstanding orders.
Next: diagnose the fill-rate gap on a separate seed, then run more seeds.
