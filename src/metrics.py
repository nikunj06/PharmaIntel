"""KPIs for one simulated run. Money in rupees."""


def summarise(daily, outstanding, cap):
    t = daily.drop(columns="date").sum()
    average = daily["inventory"].mean()
    return {
        "avg_inventory_rs": average / 100,
        "fill_rate_pct": 100 * t["sold"] / max(t["demand"], 1),
        "essential_fill_pct": 100 * t["essential_sold"] / max(t["essential_demand"], 1),
        "stockout_pct": 100 * t["stockouts"] / max(t["demand_days"], 1),
        "unmet_units": int(t["demand"] - t["sold"]),
        "expiry_loss_rs": t["expired"] / 100,
        "revenue_rs": t["revenue"] / 100,
        "gross_profit_rs": (t["revenue"] - t["cogs"]) / 100,
        "inv_adjusted_gp_rs": (t["revenue"] - t["cogs"] - t["expired"]) / 100,
        "turnover_in_period": t["cogs"] / max(average, 1),
        "ordered_rs": t["ordered"] / 100,
        "received_rs": t["received"] / 100,
        "closing_inventory_rs": daily["inventory"].iloc[-1] / 100,
        "outstanding_rs": outstanding / 100,
        "cap_breaches": int((daily["ordered"] > cap).sum()),
    }


def meets_target(ours, base, max_drop_pp):
    """Availability held, and less inventory or less expiry loss."""
    held = all(ours[k] >= base[k] - max_drop_pp
               for k in ("fill_rate_pct", "essential_fill_pct"))
    better = (ours["avg_inventory_rs"] < base["avg_inventory_rs"]
              or ours["expiry_loss_rs"] < base["expiry_loss_rs"])
    return bool(held and better)
