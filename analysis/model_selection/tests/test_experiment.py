from dataclasses import replace

import numpy as np
import pytest

from model_selection.candidates import (
    CANDIDATES,
    CandidateSpec,
    PastFullRate,
    TrainedClassifier,
    _build_logistic,
)
from model_selection.experiment import plan_period, run_experiment
from tests.helpers import make_row, make_rows, weekdays

SPECS = {spec.id: spec for spec in CANDIDATES}


def _probabilities(rows, day):
    result = run_experiment(rows, bootstrap_samples=10)
    mask = [row.service_date == day for row in result.rows]
    return {c.spec.id: c.probabilities[mask] for c in result.candidates}


def test_evaluation_starts_after_ten_training_days():
    assert plan_period(make_rows(10)).eval_days == ()
    period = plan_period(make_rows(11))
    assert period.warmup_days == tuple(weekdays(10))
    assert period.eval_days == (weekdays(11)[-1],)
    assert not period.is_complete


def _rows_with_full_trips(day_count, full_per_day):
    return [
        make_row(day, trip=trip, label=int(trip < full_per_day))
        for day in weekdays(day_count)
        for trip in range(6)
    ]


def test_evaluation_stops_on_first_day_meeting_both_conditions():
    enough = plan_period(_rows_with_full_trips(50, full_per_day=4))
    assert enough.is_complete
    assert len(enough.eval_days) == 30  # 만차 100건은 25일째에 찼지만 30일을 채운다
    assert len(enough.unused_days) == 10

    few_full = plan_period(_rows_with_full_trips(50, full_per_day=3))
    assert few_full.is_complete
    assert len(few_full.eval_days) == 34  # 30일이 지나도 만차 100건까지 이어 간다


def test_later_days_do_not_change_earlier_predictions():
    rows = make_rows(13)
    target_day, last_day = weekdays(13)[-2:]
    changed = [
        replace(row, label=1 - row.label, seats=29 - row.seats)
        if row.service_date == last_day
        else row
        for row in rows
    ]

    before, after = _probabilities(rows, target_day), _probabilities(changed, target_day)
    for candidate_id in SPECS:
        np.testing.assert_array_equal(before[candidate_id], after[candidate_id])


def test_same_day_labels_do_not_change_trained_predictions():
    rows = make_rows(11)
    day = weekdays(11)[-1]
    changed = [replace(r, label=1 - r.label) if r.service_date == day else r for r in rows]

    before, after = _probabilities(rows, day), _probabilities(changed, day)
    for candidate_id in ("M0", "M3", "M4"):
        np.testing.assert_array_equal(before[candidate_id], after[candidate_id])


class _DateRecorder:
    """fit·predict 가 받은 날짜를 설정별로 적어 두는 가짜 후보."""

    def __init__(self, seen, setting):
        self._seen, self._name = seen, setting["name"]

    def _record(self, rows):
        self._seen[self._name].update(row.service_date for row in rows)

    def fit(self, rows):
        self._record(rows)
        return self

    def predict(self, rows):
        self._record(rows)
        return np.full(len(rows), 0.5)


def test_setting_selection_never_sees_evaluation_days():
    seen = {"picked": set(), "rejected": set()}
    spec = CandidateSpec(
        "M3",
        "기록용",
        lambda setting: _DateRecorder(seen, setting),
        settings=({"name": "picked"}, {"name": "rejected"}),
        is_trained=True,
    )
    result = run_experiment(
        make_rows(14), specs=(SPECS["M0"], SPECS["M2"], spec), bootstrap_samples=10
    )

    assert result.candidates[-1].setting == {"name": "picked"}  # 동점이면 앞의 설정
    assert seen["rejected"] == set(weekdays(10))
    assert seen["picked"] == set(weekdays(14))


def test_row_order_does_not_change_the_result():
    rows = make_rows(12)
    specs = (SPECS["M0"], SPECS["M2"], SPECS["M3"])
    ordered = run_experiment(rows, specs=specs, bootstrap_samples=10)
    reversed_days = run_experiment(rows[::-1], specs=specs, bootstrap_samples=10)
    for left, right in zip(ordered.candidates, reversed_days.candidates, strict=True):
        assert left.brier == pytest.approx(right.brier)


def test_missing_similar_case_probability_uses_past_rate_and_lowers_coverage():
    rows = make_rows(12)
    result = run_experiment(rows, bootstrap_samples=10)
    by_id = {candidate.spec.id: candidate for candidate in result.candidates}
    lacks_cases = np.array([not row.has_enough_cases for row in result.rows])

    assert by_id["M2"].coverage == pytest.approx(11 / 12)
    np.testing.assert_array_equal(
        by_id["M2"].probabilities[lacks_cases], by_id["M0"].probabilities[lacks_cases]
    )
    np.testing.assert_allclose(by_id["M2"].probabilities[~lacks_cases], 6 / 20)
    assert by_id["M0"].coverage == 1.0


def test_past_rate_is_grouped_and_falls_back_to_overall():
    model = PastFullRate().fit(
        [make_row(trip=1, label=1), make_row(trip=2, label=0), make_row(trip=3, lead=5, label=0)]
    )
    predictions = model.predict([make_row(), make_row(lead=5), make_row(route="1306")])
    np.testing.assert_allclose(predictions, [1 / 2, 0, 1 / 3])


def test_trained_classifier_handles_single_class_history():
    history = [make_row(trip=1), make_row(trip=2)]
    model = TrainedClassifier(_build_logistic, {"alpha": 1.0}).fit(history)
    np.testing.assert_array_equal(model.predict([make_row(seats=0)]), [0.0])


def test_trained_models_learn_that_fewer_seats_mean_higher_risk():
    rows = make_rows(15)
    for candidate_id in ("M3", "M4"):
        spec = SPECS[candidate_id]
        model = spec.build(spec.settings[0]).fit(rows)
        few, many = model.predict([make_row(seats=1), make_row(seats=28)])
        assert few > many


def test_experiment_is_reproducible():
    rows = make_rows(13)
    first = run_experiment(rows, bootstrap_samples=100)
    second = run_experiment(rows, bootstrap_samples=100)
    for left, right in zip(first.candidates, second.candidates, strict=True):
        np.testing.assert_array_equal(left.probabilities, right.probabilities)
        assert left.difference_interval == right.difference_interval
