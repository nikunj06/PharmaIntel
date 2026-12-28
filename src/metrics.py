"""KPIs for one simulated run. Money in rupees."""
import pandas as pd


def summarise(daily, outstanding, cap):
    t = daily.drop(columns="date").sum()
    average = daily["inventory"].mean()

    def ratio(top, bottom, scale=1):
        return scale * top / bottom if bottom else None  # undefined, not zero

    return {
        "avg_inventory_rs": average / 100,
        "fill_rate_pct": ratio(t["sold"], t["demand"], 100),
        "essential_fill_pct": ratio(t["essential_sold"], t["essential_demand"], 100),
        "stockout_pct": ratio(t["stockouts"], t["demand_days"], 100),
        "unmet_units": int(t["demand"] - t["sold"]),
        "expiry_loss_rs": t["expired"] / 100,
        "revenue_rs": t["revenue"] / 100,
        "gross_profit_rs": (t["revenue"] - t["cogs"]) / 100,
        "inv_adjusted_gp_rs": (t["revenue"] - t["cogs"] - t["expired"]) / 100,
        "turnover_in_period": ratio(t["cogs"], average),
        "ordered_rs": t["ordered"] / 100,
        "received_rs": t["received"] / 100,
        "closing_inventory_rs": daily["inventory"].iloc[-1] / 100,
        "outstanding_rs": outstanding / 100,
        "cap_breaches": int((daily["ordered"] > cap).sum()),
    }


def meets_target(ours, base, max_drop_pp):
    """True or False; None when availability cannot be measured."""
    keys = ("fill_rate_pct", "essential_fill_pct")
    if any(pd.isna(run[k]) for run in (ours, base) for k in keys):
        return None
    held = all(ours[k] >= base[k] - max_drop_pp for k in keys)
    better = (ours["avg_inventory_rs"] < base["avg_inventory_rs"]
              or ours["expiry_loss_rs"] < base["expiry_loss_rs"])
    return bool(held and better)
