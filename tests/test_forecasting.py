import numpy as np
import pandas as pd

from src.forecasting import baselines, repair, score, target


def frame(values):
    return pd.DataFrame({1: values}, index=pd.date_range("2025-01-01", periods=len(values)))


def test_forecasts_ignore_the_future():
    a = frame([float(i % 5) for i in range(60)])
    b = a.copy()
    b.iloc[40:] = 999
    for name, pred in baselines(repair(a)).items():
        pd.testing.assert_frame_equal(pred.iloc[:40], baselines(repair(b))[name].iloc[:40])


def test_target_and_censoring():
    assert target(frame([1, 2, 3, 4]), 2).iloc[0, 0] == 2.5
    assert repair(frame([2, 4, np.nan])).iloc[2, 0] == 3


def test_zero_demand_has_no_wape():
    assert score(frame([1, 1]), frame([0, 0]))["wape"] is None
