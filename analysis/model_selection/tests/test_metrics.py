from datetime import date

import numpy as np
import pytest

from model_selection.metrics import (
    brier_by_trip,
    brier_difference_interval,
    calibration_error,
    count_alerts,
    mean_brier,
)
from tests.helpers import make_row


def test_brier_averages_leads_within_a_trip_first():
    rows = [
        make_row(trip=1, lead=5, label=1),
        make_row(trip=1, lead=10, label=1),
        make_row(trip=2, lead=5, label=0),
    ]
    probabilities = np.array([1.0, 0.0, 1.0])

    assert list(brier_by_trip(rows, probabilities).values()) == [0.5, 1.0]
    assert mean_brier(rows, probabilities) == 0.75  # 행 평균(2/3)이 아니다


def test_calibration_error_weights_bins_by_row_count():
    rows = [make_row(trip=i, label=label) for i, label in enumerate([1, 0, 0, 0, 1])]
    probabilities = np.array([0.25, 0.25, 0.25, 0.25, 0.9])

    # 0.2~0.3 구간은 4건 중 1건이 만차라 오차 0, 0.9 구간은 오차 0.1
    assert calibration_error(rows, probabilities) == pytest.approx(0.1 / 5)


def test_calibration_bin_edges_belong_to_the_upper_bin():
    rows = [make_row(trip=1, label=1), make_row(trip=2, label=0)]

    # 0.7 과 0.65 는 다른 구간이어야 한다. 같은 구간으로 묶이면 0.175 가 된다.
    assert calibration_error(rows, np.array([0.7, 0.65])) == pytest.approx((0.3 + 0.65) / 2)
    assert calibration_error(rows, np.array([1.0, 0.0])) == 0


def test_alert_threshold_is_inclusive():
    rows = [make_row(trip=i, label=label) for i, label in enumerate([1, 0, 1, 0])]
    counts = count_alerts(rows, np.array([0.7, 0.7, 0.69, 0.1]))

    assert (counts.true_alerts, counts.false_alerts, counts.missed) == (1, 1, 1)
    assert counts.recall == counts.precision == 0.5


def test_alert_rates_are_none_without_denominator():
    counts = count_alerts([make_row(label=0)], np.array([0.1]))
    assert counts.recall is None
    assert counts.precision is None


def test_difference_interval_resamples_days():
    days = [date(2027, 1, 4), date(2027, 1, 5)]
    rows = [make_row(day, trip=trip, label=0) for day in days for trip in range(50)]
    reference = np.zeros(100)
    candidate = np.array([0.0] * 50 + [1.0] * 50)  # 첫날은 같고 둘째 날만 나쁘다

    interval = brier_difference_interval(rows, candidate, reference)

    # 날짜가 둘뿐이라 재추출 평균은 0, 0.5, 1 만 나온다. 운행을 뽑으면 0.5 근처로 좁아진다.
    assert (interval.low, interval.high) == (0.0, 1.0)


def test_difference_interval_needs_two_days():
    rows = [make_row(trip=1), make_row(trip=2)]
    assert brier_difference_interval(rows, np.zeros(2), np.zeros(2)) is None
