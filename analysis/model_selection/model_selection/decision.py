"""판정 기준(docs/model-selection.md 5장) 중 무료 후보에 해당하는 1·2·4·5번.

3번(Jev 채택 조건)은 M7·M8 을 구현할 때 더한다.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from model_selection.candidates import BASELINE_ID, CURRENT_SERVICE_ID
from model_selection.experiment import CandidateResult, EvaluationPeriod
from model_selection.protocol import CALIBRATION_ERROR_MAX

# 정확히 10%p 인 값이 부동소수 오차로 기준을 넘지 않게 한다.
_ROUNDING_TOLERANCE = 1e-9


@dataclass(frozen=True)
class Verdict:
    free_best_id: str | None  # '무료 최선'. 판정을 미뤘으면 None
    # 확률 공개를 미뤄야 하는가: 보정 오차가 기준을 넘거나 과거 평균(M0)보다 낫지 않으면 True.
    should_withhold_probability: bool | None
    reasons: tuple[str, ...]


def _is_calibrated(result: CandidateResult) -> bool:
    return result.calibration_error <= CALIBRATION_ERROR_MAX + _ROUNDING_TOLERANCE


def _beats_current_service(result: CandidateResult) -> bool:
    interval = result.difference_interval
    return result.brier_difference < 0 and interval is not None and interval.high < 0


def decide(results: Sequence[CandidateResult], period: EvaluationPeriod) -> Verdict:
    """평가 결과를 판정 기준에 대입한다. 평가가 끝나지 않았으면 판정하지 않는다."""
    if not period.is_complete:
        return Verdict(None, None, ("평가 종료 조건을 아직 채우지 못해 판정하지 않는다.",))

    by_id = {result.spec.id: result for result in results}
    reasons: list[str] = []
    calibrated = []
    for result in results:
        if _is_calibrated(result):
            calibrated.append(result)
        else:
            reasons.append(
                f"{result.spec.id}: 보정 오차 {result.calibration_error * 100:.1f}%p 로 기준"
                f" {CALIBRATION_ERROR_MAX * 100:.0f}%p 를 넘어 뺐다."
            )

    free_best = by_id[CURRENT_SERVICE_ID]
    if not calibrated:
        reasons.append("보정 오차 기준을 지킨 후보가 없어 지금 방식(M2)을 바꾸지 않는다.")
    trained = [result for result in calibrated if result.spec.is_trained]
    if trained:
        challenger = min(trained, key=lambda result: result.brier)
        if _beats_current_service(challenger):
            free_best = challenger
            reasons.append(
                f"{challenger.spec.id}: M2 보다 Brier 가 낮고 차이의 95% 신뢰구간이 0 을"
                " 포함하지 않는다."
            )
        else:
            reasons.append(
                f"{challenger.spec.id}: 학습 모델 중 Brier 가 가장 낮지만 M2 보다 분명히"
                " 낫다고 할 수 없어 M2 를 유지한다."
            )
    elif calibrated:
        reasons.append("보정 오차 기준을 지킨 학습 모델이 없어 M2 를 유지한다.")

    has_predictive_power = free_best.brier < by_id[BASELINE_ID].brier
    if not _is_calibrated(free_best):
        reasons.append(
            f"{free_best.spec.id}: 대신할 방법이 없어 유지하지만 보정 오차가 기준을 넘으므로"
            " 확률 공개를 미룬다."
        )
    if not has_predictive_power:
        reasons.append(
            f"{free_best.spec.id} 의 Brier 가 과거 평균(M0)보다 낮지 않다."
            " 예측력이 확인되지 않아 확률 공개를 미룬다."
        )
    should_withhold = not (has_predictive_power and _is_calibrated(free_best))
    return Verdict(free_best.spec.id, should_withhold, tuple(reasons))
