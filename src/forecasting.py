"""Forecast mean daily demand over the next h days, using data up to each origin."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor


def sales_matrix(conn):
    """Days x products. Stockout days are censored, so NaN."""
    s = pd.read_sql("SELECT * FROM daily_sales", conn)
    wide = s.pivot(index="sale_date", columns="product_id", values="units_sold")
    flags = s.pivot(index="sale_date", columns="product_id", values="stockout_flag")
    wide.index = flags.index = pd.to_datetime(wide.index)
    return wide.mask(flags == 1)


def repair(raw):
    """Replace censored days with the mean of earlier observed days only."""
    past = raw.rolling(28, min_periods=1).mean().shift(1)
    return raw.fillna(past).fillna(0.0)


def baselines(x):
    return {
        "naive": x,
        "ma7": x.rolling(7, min_periods=1).mean(),
        "ma30": x.rolling(30, min_periods=1).mean(),
        "exp_smoothing": x.ewm(alpha=0.2, adjust=False).mean(),
    }


def features(x):
    frames = {f"lag{k}": x.shift(k - 1) for k in (1, 7, 14, 28)}
    frames |= {f"mean{w}": x.rolling(w, min_periods=1).mean() for w in (7, 30)}
    frames["std7"] = x.rolling(7, min_periods=2).std()
    table = pd.DataFrame({name: f.stack(future_stack=True) for name, f in frames.items()})
    days = table.index.get_level_values(0)
    table["weekday"], table["month"] = days.day_of_week, days.month
    return table


def target(raw, horizon):
    """Mean of days t+1..t+h; NaN if any is censored or unknown."""
    return raw.rolling(horizon).mean().shift(-horizon)


def ml_forecast(raw, horizon, fit_before):
    """Pooled model. Training targets end before row number fit_before."""
    x = repair(raw)
    table, y = features(x), target(raw, horizon).stack(future_stack=True)
    last_origin = raw.index[fit_before - horizon - 1]
    train = (table.index.get_level_values(0) <= last_origin) & y.notna().to_numpy()
    model = HistGradientBoostingRegressor(
        loss="poisson", max_iter=150, learning_rate=0.05, min_samples_leaf=40,
        early_stopping=False, random_state=42)
    model.fit(table[train], y[train])
    return pd.Series(model.predict(table), index=table.index).unstack()


def score(pred, actual):
    mask = actual.notna() & pred.notna()
    error = (pred - actual).where(mask)
    total = float(actual.where(mask).sum().sum())
    abs_sum = float(error.abs().sum().sum())
    return {
        "mae": abs_sum / max(int(mask.sum().sum()), 1),
        "wape": abs_sum / total if total else None,
        "bias": float(error.sum().sum()) / total if total else None,  # + is over
    }


def cumulative_sigma(mean_errors, horizon):
    """Errors are of the h-day mean, so the h-day total error is h times larger."""
    return mean_errors.std() * horizon


def evaluate(raw, horizon, window=22):
    """Choose on the validation window; report the later test window separately."""
    n = len(raw)
    if n < 2 * window + 45:
        raise ValueError("not enough history for this evaluation")
    x, y = repair(raw), target(raw, horizon)
    spans = {"validation": (n - 2 * window, n - window), "test": (n - window, n)}
    results, chosen_preds = [], {}
    for split, (a, b) in spans.items():
        preds = baselines(x) | {"gradient_boosting": ml_forecast(raw, horizon, a)}
        origins = raw.index[a - 1:b - horizon]
        for name, pred in preds.items():
            results.append({"split": split, "model": name,
                            **score(pred.loc[origins], y.loc[origins])})
            if split == "validation":
                chosen_preds[name] = (pred.loc[origins] - y.loc[origins])
    table = pd.DataFrame(results)
    best = table[table["split"] == "validation"].sort_values("wape").iloc[0]["model"]
    sigma = cumulative_sigma(chosen_preds[best], horizon)  # per product
    return table, best, sigma.fillna(0.0)


def latest_forecast(raw, horizon, model):
    if model == "gradient_boosting":
        return ml_forecast(raw, horizon, len(raw)).iloc[-1].clip(lower=0)
    return baselines(repair(raw))[model].iloc[-1]
