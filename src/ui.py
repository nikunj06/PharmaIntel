"""Dashboard pages. Calculations live in the analytical modules."""
import json
import subprocess
import sys
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

import config
from src.database import connect
from src.forecasting import evaluate, latest_forecast, sales_matrix
from src.ingestion import COLUMNS, analyse_upload, sample_tables, validate
from src.inventory import analyse, project_expiry
from src.metrics import meets_target
from src.procurement import SolverError
from src.service import build_plan
from src.utils import rupees


def ensure_data():
    if not (config.DB_PATH.exists() and (config.DATA_DIR / "scenario.json").exists()):
        subprocess.run([sys.executable, "-m", "scripts.generate_demo_data", "dev",
                        "--reset"], cwd=config.ROOT, check=True)


@st.cache_data
def load(stamp):
    with connect(config.DB_PATH) as conn:
        report = analyse(conn).reset_index()
        raw = sales_matrix(conn)
        sales = pd.read_sql("SELECT * FROM daily_sales", conn)
        batches = pd.read_sql(
            """SELECT b.batch_id, b.product_id, b.expiry_date,
                      b.unit_cost_paise AS cost, SUM(m.quantity_change) AS qty
               FROM batches b JOIN inventory_movements m USING (batch_id)
               GROUP BY b.batch_id HAVING qty > 0""", conn)
    cap = json.loads((config.DATA_DIR / "scenario.json").read_text())["daily_cap_paise"]
    return report, raw, sales, batches, cap


def data():
    ensure_data()
    result = load(config.DB_PATH.stat().st_mtime)
    st.caption(f"Synthetic demonstration data, as of {result[1].index[-1].date()}")
    return result


def money(frame):
    out = frame.copy()
    for column in [c for c in out if c.endswith("_paise")]:
        out[column.replace("_paise", "_rs")] = out.pop(column) / 100
    return out


def overview():
    st.title("Executive overview")
    report, _, sales, _, _ = data()
    low = report[report["days_cover"].fillna(999) < 3]
    a, b, c, d = st.columns(4)
    a.metric("Inventory at cost", rupees(report["value_paise"].sum()))
    b.metric("Products", len(report))
    c.metric("Projected expiry exposure", rupees(report["exposure_paise"].sum()))
    d.metric("Under 3 days of cover", len(low))
    trend = sales.groupby("sale_date", as_index=False)["revenue_paise"].sum()
    trend["revenue_rs"] = trend["revenue_paise"] / 100
    st.plotly_chart(px.line(trend, x="sale_date", y="revenue_rs",
                            title="Daily sales revenue (₹)"), width="stretch")
    value = report.groupby("category", as_index=False)["value_paise"].sum()
    value["value_rs"] = value["value_paise"] / 100
    st.plotly_chart(px.bar(value, x="value_rs", y="category", orientation="h",
                           title="Inventory at cost by category (₹)"), width="stretch")
    st.subheader("Review first: lowest cover")
    st.dataframe(low.sort_values("days_cover")[
        ["product_name", "usable_units", "days_cover", "abc"]], hide_index=True)


def inventory():
    st.title("Inventory intelligence")
    report, raw, _, batches, _ = data()
    a, b, c = st.columns(3)
    category = a.multiselect("Category", sorted(report["category"].unique()))
    classes = b.multiselect("ABC class", ["A", "B", "C"])
    search = c.text_input("Search product")
    view = report
    if category:
        view = view[view["category"].isin(category)]
    if classes:
        view = view[view["abc"].isin(classes)]
    view = view[view["product_name"].str.contains(search, case=False, regex=False)]
    if st.checkbox("Essential only"):
        view = view[view["essential_stock"] > 0]
    if st.checkbox("Slow-moving only (no 30-day sales, or over 90 days of cover)"):
        view = view[view["slow_moving"]]
    if st.checkbox("With projected expiry only"):
        view = view[view["predicted_unsold"] > 0]
    table = money(view)
    st.dataframe(table, hide_index=True)
    st.download_button("Download CSV", table.to_csv(index=False), "inventory.csv")
    if view.empty:
        return
    name = st.selectbox("Batch drill-down", view["product_name"])
    row = report[report["product_name"] == name].iloc[0]
    as_of = raw.index[-1].date()
    own = [{"batch_id": r.batch_id, "expiry": date.fromisoformat(r.expiry_date),
            "qty": r.qty, "cost": r.cost}
           for r in batches[batches["product_id"] == row["product_id"]].itertuples()]
    unsold = project_expiry(own, row["avg_30d"], as_of)
    st.dataframe(pd.DataFrame(
        [{"batch": x["batch_id"], "expiry": x["expiry"], "units": x["qty"],
          "projected_unsold": unsold[x["batch_id"]]}
         for x in sorted(own, key=lambda x: x["expiry"])]), hide_index=True)
    st.caption("Projection assumes the 30-day average rate continues (FEFO).")


@st.cache_data
def compare(raw, horizon):
    table, best, _ = evaluate(raw, horizon)
    return table, best, latest_forecast(raw, horizon, best)


def forecasting():
    st.title("Demand forecasting")
    report, raw, _, _, _ = data()
    names = dict(zip(report["product_name"], report["product_id"]))
    pid = names[st.selectbox("Product", list(names))]
    horizon = st.selectbox("Horizon (days)", [1, 2, 3, 7], index=2)
    table, best, forecast = compare(raw, horizon)
    st.metric(f"Forecast, mean units per day ({best})", f"{forecast[pid]:.1f}")
    history = raw[pid].rename("units").rename_axis("date").reset_index()
    figure = px.line(history, x="date", y="units", title="Observed sales")
    ahead = pd.date_range(raw.index[-1], periods=horizon + 1)[1:]
    figure.add_scatter(x=ahead, y=[forecast[pid]] * horizon, name="Forecast")
    st.plotly_chart(figure, width="stretch")
    if raw[pid].isna().any():
        st.warning(f"{raw[pid].isna().sum()} stockout days are hidden (censored).")
    st.subheader("Portfolio comparison (not just this product)")
    st.dataframe(table, hide_index=True)
    st.caption("Chosen by lowest validation WAPE. Positive bias means over-forecasting.")


def procurement():
    st.title("Procurement optimisation")
    _, raw, _, _, cap = data()
    budget = st.number_input("Daily cap (₹)", 0, value=round(cap / 100), step=500)
    holding = st.slider("Annual carrying rate", 0.0, 0.5, config.HOLDING_RATE_ANNUAL)
    shelf = st.slider("Assumed shelf life of new stock (days)", 15, 365,
                      config.ASSUMED_SHELF_DAYS)
    if st.button("Run optimisation", type="primary"):
        st.session_state.pop("plan", None)
        try:
            with connect(config.DB_PATH) as conn:
                st.session_state["plan"] = (
                    build_plan(conn, raw, budget * 100, holding, shelf), budget)
        except SolverError as error:
            st.error(f"Optimisation failed: {error}")
    if "plan" not in st.session_state:
        return
    plan, used_budget = st.session_state["plan"]
    if plan.empty:
        st.success("Nothing to buy today.")
        return
    spent = plan["cost_paise"].sum()
    a, b, c = st.columns(3)
    a.metric("Recommended spend", rupees(spent))
    b.metric("Left under cap", rupees(used_budget * 100 - spent))
    c.metric("Products to buy", int((plan["packs"] > 0).sum()))
    if plan["essential_shortfall"].sum():
        st.error(f"Essential shortfall: {plan['essential_shortfall'].sum()} units.")
    table = money(plan)
    st.dataframe(table, hide_index=True)
    st.download_button("Download CSV", table.to_csv(index=False), "purchase_plan.csv")
    st.caption("For human review. No order is placed.")


def impact():
    st.title("Business impact")
    path = config.ROOT / "results" / "metrics"
    if not (path / "summary.csv").exists():
        st.info("Run: python -m scripts.run_evaluation")
        return
    summary = pd.read_csv(path / "summary.csv")
    daily = pd.read_csv(path / "daily.csv")
    st.warning("Simulated outcomes: synthetic data, one seed. Not real savings.")
    scenario = st.selectbox("Scenario", summary["scenario"].unique())
    rows = summary[summary["scenario"] == scenario].set_index("strategy")
    run = daily[daily["scenario"] == scenario].copy()
    st.caption(f"Evaluation period: {run['date'].min()} to {run['date'].max()}")
    st.dataframe(rows.drop(columns="scenario").T.round(1))
    ours = rows.loc["C_pharmaintel"]
    for name in ("A_min_stock", "B_average"):
        base = rows.loc[name]
        met = meets_target(ours, base, config.MAX_FILL_RATE_DROP_PP)
        st.markdown(
            f"**Against {name}: target {({True: 'met', False: 'not met'}).get(met, 'unavailable')}.** Fill rate "
            f"{ours['fill_rate_pct'] - base['fill_rate_pct']:+.1f} points; average "
            f"inventory {rupees(100 * (ours['avg_inventory_rs'] - base['avg_inventory_rs']))}.")
    run["inventory_rs"] = run["inventory"] / 100
    run["cumulative_expiry_rs"] = run.groupby("strategy")["expired"].cumsum() / 100
    for column, title in [("inventory_rs", "Inventory at cost (₹)"),
                          ("cumulative_expiry_rs", "Cumulative expiry loss (₹)")]:
        st.plotly_chart(px.line(run, x="date", y=column, color="strategy",
                                title=title), width="stretch")
    st.download_button("Download results", summary.to_csv(index=False), "results.csv")


def importer():
    st.subheader("Import your CSV files")
    st.warning("Do not upload patient data or confidential records to a public demo.")
    st.caption("Needs 90+ days of daily sales, including zero days. Outstanding orders "
               "are not imported. Files are processed in a temporary database.")
    samples = sample_tables()
    files = {}
    for column, name in zip(st.columns(4), COLUMNS):
        column.download_button(f"Sample {name}.csv", samples[name].to_csv(index=False),
                               f"{name}.csv")
        files[name] = column.file_uploader(f"{name}.csv", type="csv", key=name)
    cap = st.number_input("Daily cap for uploaded data (₹)", 0, value=5000, step=500)
    if st.button("Validate and analyse", disabled=not all(files.values())):
        st.session_state.pop("upload", None)
        try:
            tables = {}
            for name, file in files.items():
                file.seek(0)
                tables[name] = pd.read_csv(file)
            clean, errors = validate(tables)
            if errors:
                st.error("Nothing imported:\n\n" + "\n".join(f"- {e}" for e in errors))
            else:
                st.session_state["upload"] = analyse_upload(
                    clean, cap, config.HOLDING_RATE_ANNUAL, config.ASSUMED_SHELF_DAYS)
        except Exception as error:
            st.error(f"Could not process the files: {error}")
    if "upload" in st.session_state:
        report, plan = st.session_state["upload"]
        st.success(f"Analysed {len(report)} uploaded products.")
        st.dataframe(money(report), hide_index=True)
        st.markdown("**Purchase plan**")
        if plan.empty:
            st.write("Nothing to buy.")
        else:
            table = money(plan)
            st.dataframe(table, hide_index=True)
            st.download_button("Download plan", table.to_csv(index=False), "plan.csv")


def settings():
    st.title("Data and settings")
    data()
    importer()
    st.subheader("Assumptions (edit in config.py)")
    st.json({"seed": config.SEED, "carrying_rate": config.HOLDING_RATE_ANNUAL,
             "new_stock_shelf_days": config.ASSUMED_SHELF_DAYS,
             "max_fill_rate_drop_points": config.MAX_FILL_RATE_DROP_PP,
             "scenarios": config.SCENARIOS})
    st.subheader("Limitations")
    st.markdown(
        "- All data is synthetic; one stakeholder interview, no real records.\n"
        "- Unmet demand is lost; censored days are only approximated.\n"
        "- CSV import excludes outstanding orders; Excel is not supported.\n"
        "- Recommendations need pharmacist review.")
