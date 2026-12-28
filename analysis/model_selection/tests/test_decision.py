import numpy as np
import pytest

from model_selection.candidates import CANDIDATES
from model_selection.decision import decide
from model_selection.experiment import CandidateResult, EvaluationPeriod
from model_selection.metrics import AlertCounts, Interval
from tests.helpers import weekdays

SPECS = {spec.id: spec for spec in CANDIDATES}


def _period(eval_days=30, full_trips=100):
    return EvaluationPeriod(
        warmup_days=(),
        eval_days=tuple(weekdays(eval_days)),
        unused_days=(),
        trip_count=600,
        full_trip_count=full_trips,
    )


def _result(candidate_id, brier, *, high=0.01, calibration=0.05):
    difference = brier - 0.10  # M2 의 Brier 를 0.10 으로 둔다
    return CandidateResult(
        spec=SPECS[candidate_id],
        setting={},
        probabilities=np.array([]),
        coverage=1.0,
        brier=brier,
        brier_difference=difference,
        difference_interval=Interval(low=difference - 0.02, high=high),
        calibration_error=calibration,
        alerts=AlertCounts(0, 0, 0),
        brier_by_lead={},
        brier_by_route={},
    )


def _results(**changes):
    results = {
        "M0": _result("M0", 0.15),
        "M1": _result("M1", 0.20),
        "M2": _result("M2", 0.10),
        "M3": _result("M3", 0.09),
        "M4": _result("M4", 0.11),
    }
    return list((results | changes).values())


@pytest.mark.parametrize("period", [_period(eval_days=29), _period(full_trips=99)])
def test_no_verdict_before_the_end_condition(period):
    assert decide(_results(), period).free_best_id is None


def test_trained_model_wins_only_when_interval_excludes_zero():
    assert decide(_results(), _period()).free_best_id == "M2"
    clear = _results(M3=_result("M3", 0.09, high=-0.001))
    assert decide(clear, _period()).free_best_id == "M3"
    touching = _results(M3=_result("M3", 0.09, high=0.0))
    assert decide(touching, _period()).free_best_id == "M2"


def test_only_the_lowest_brier_trained_model_challenges():
    # 5장 2번: 가장 낮은 모델이 분명히 낫지 않으면 M2 다. 다음 모델로 내려가 고르지 않는다.
    results = _results(M3=_result("M3", 0.080), M4=_result("M4", 0.085, high=-0.001))
    assert decide(results, _period()).free_best_id == "M2"


def test_poorly_calibrated_model_is_removed_before_comparison():
    results = _results(
        M3=_result("M3", 0.05, high=-0.01, calibration=0.1001),
        M4=_result("M4", 0.08, high=-0.001, calibration=0.10),
    )
    verdict = decide(results, _period())
    assert verdict.free_best_id == "M4"
    assert any(reason.startswith("M3: 보정 오차") for reason in verdict.reasons)


def test_nothing_changes_when_every_candidate_is_poorly_calibrated():
    briers = {"M0": 0.15, "M1": 0.20, "M2": 0.10, "M3": 0.05, "M4": 0.06}
    results = [
        _result(candidate_id, brier, high=-0.01, calibration=0.2)
        for candidate_id, brier in briers.items()
    ]
    verdict = decide(results, _period())
    assert verdict.free_best_id == "M2"  # 보정 기준이 없었다면 M3 가 된다
    assert verdict.should_withhold_probability is True


def test_poorly_calibrated_current_service_is_kept_but_not_published():
    results = _results(M2=_result("M2", 0.10, calibration=0.15))
    verdict = decide(results, _period())
    assert verdict.free_best_id == "M2"
    assert verdict.should_withhold_probability is True


def test_calibration_limit_ignores_floating_point_noise():
    results = _results(M3=_result("M3", 0.05, high=-0.01, calibration=0.4 - 0.3))
    assert 0.4 - 0.3 > 0.10
    assert decide(results, _period()).free_best_id == "M3"


def test_baseline_never_wins_and_flags_missing_predictive_power():
    verdict = decide(_results(M0=_result("M0", 0.05, high=-0.01)), _period())
    assert verdict.free_best_id == "M2"
    assert verdict.should_withhold_probability is True
    assert decide(_results(), _period()).should_withhold_probability is False
