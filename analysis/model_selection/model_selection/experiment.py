"""날짜 순서 평가(docs/model-selection.md 4장).

어느 날을 예측할 때는 그 전날까지의 행으로만 학습한다. 평가는 종료 조건을 처음 채운 날에 끝낸다.
그 뒤 데이터가 더 있어도 쓰지 않는다. 결과가 좋을 때 골라서 멈추는 일을 막으려는 것이다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

from model_selection.candidates import (
    BASELINE_ID,
    CANDIDATES,
    CURRENT_SERVICE_ID,
    CandidateSpec,
    Setting,
)
from model_selection.dataset import EvalRow
from model_selection.metrics import (
    AlertCounts,
    Interval,
    brier_difference_interval,
    calibration_error,
    count_alerts,
    mean_brier,
)
from model_selection.protocol import (
    BOOTSTRAP_SAMPLES,
    LEAD_TIMES_MIN,
    MIN_EVAL_DAYS,
    MIN_EVAL_FULL_TRIPS,
    MIN_TRAIN_DAYS,
    ROUTE_NAMES,
    SETTING_MIN_TRAIN_DAYS,
)


@dataclass(frozen=True)
class EvaluationPeriod:
    warmup_days: tuple[date, ...]  # 학습에만 쓰는 첫 평일들
    eval_days: tuple[date, ...]
    unused_days: tuple[date, ...]  # 종료 조건을 채운 뒤라 쓰지 않은 날
    trip_count: int
    full_trip_count: int

    @property
    def is_complete(self) -> bool:
        return _is_complete(len(self.eval_days), self.full_trip_count)


@dataclass(frozen=True)
class CandidateResult:
    spec: CandidateSpec
    setting: Setting
    probabilities: np.ndarray  # 확률을 내지 못한 행은 M0 값으로 채웠다
    coverage: float  # 스스로 확률을 낸 행의 비율
    brier: float
    brier_difference: float  # M2 와의 차이. 음수면 더 낫다
    difference_interval: Interval | None
    calibration_error: float
    alerts: AlertCounts
    brier_by_lead: Mapping[int, float]
    brier_by_route: Mapping[str, float]


@dataclass(frozen=True)
class ExperimentResult:
    period: EvaluationPeriod
    rows: tuple[EvalRow, ...]  # 평가한 행
    candidates: tuple[CandidateResult, ...]  # 평가를 시작하지 못했으면 비어 있다


def _is_complete(eval_day_count: int, full_trip_count: int) -> bool:
    return eval_day_count >= MIN_EVAL_DAYS and full_trip_count >= MIN_EVAL_FULL_TRIPS


def plan_period(rows: Sequence[EvalRow]) -> EvaluationPeriod:
    """학습만 하는 날, 평가하는 날, 쓰지 않는 날을 나눈다. 예측 결과는 보지 않는다."""
    days = sorted({row.service_date for row in rows})
    labels_by_day: dict[date, dict[str, int]] = {day: {} for day in days}
    for row in rows:
        labels_by_day[row.service_date][row.trip_key] = row.label

    candidate_days = days[MIN_TRAIN_DAYS:]
    eval_days: list[date] = []
    trip_count = full_trip_count = 0
    for day in candidate_days:
        if _is_complete(len(eval_days), full_trip_count):
            break
        eval_days.append(day)
        trip_count += len(labels_by_day[day])
        full_trip_count += sum(labels_by_day[day].values())
    return EvaluationPeriod(
        warmup_days=tuple(days[:MIN_TRAIN_DAYS]),
        eval_days=tuple(eval_days),
        unused_days=tuple(candidate_days[len(eval_days) :]),
        trip_count=trip_count,
        full_trip_count=full_trip_count,
    )


def _predict_by_day(
    spec: CandidateSpec, setting: Setting, rows: Sequence[EvalRow], days: Sequence[date]
) -> np.ndarray:
    """days 의 행을 날짜순으로 예측해 이어 붙인다. 확률을 내지 못한 행은 NaN 이다."""
    predictions = []
    for day in days:
        past = [row for row in rows if row.service_date < day]
        today = [row for row in rows if row.service_date == day]
        predictions.append(spec.build(setting).fit(past).predict(today))
    return np.concatenate(predictions)


def _rows_on(rows: Sequence[EvalRow], days: Sequence[date]) -> list[EvalRow]:
    wanted = set(days)
    return [row for row in rows if row.service_date in wanted]


def choose_setting(
    spec: CandidateSpec, rows: Sequence[EvalRow], warmup_days: Sequence[date]
) -> Setting:
    """평가 시작 전 데이터만으로 설정을 정한다. 같은 표를 넣으면 늘 같은 설정이 나온다."""
    if len(spec.settings) == 1:
        return spec.settings[0]
    days = warmup_days[SETTING_MIN_TRAIN_DAYS:]
    validation = _rows_on(rows, days)
    return min(
        spec.settings,
        key=lambda setting: mean_brier(validation, _predict_by_day(spec, setting, rows, days)),
    )


def _brier_where(rows: Sequence[EvalRow], probabilities: np.ndarray, mask: list[bool]) -> float:
    selected = [row for row, keep in zip(rows, mask, strict=True) if keep]
    return mean_brier(selected, probabilities[mask]) if selected else float("nan")


def run_experiment(
    rows: Sequence[EvalRow],
    *,
    specs: Sequence[CandidateSpec] = CANDIDATES,
    bootstrap_samples: int = BOOTSTRAP_SAMPLES,
) -> ExperimentResult:
    """모든 후보를 같은 행으로 평가한다. specs 에는 M0 과 M2 가 있어야 한다."""
    # 예측은 날짜순으로 이어 붙이므로 행도 날짜순이어야 짝이 맞는다.
    rows = sorted(rows, key=lambda row: row.service_date)
    period = plan_period(rows)
    if not period.eval_days:
        return ExperimentResult(period=period, rows=(), candidates=())

    eval_rows = _rows_on(rows, period.eval_days)
    settings = {spec.id: choose_setting(spec, rows, period.warmup_days) for spec in specs}
    raw = {
        spec.id: _predict_by_day(spec, settings[spec.id], rows, period.eval_days) for spec in specs
    }
    fallback = raw[BASELINE_ID]
    filled = {
        candidate_id: np.where(np.isnan(probabilities), fallback, probabilities)
        for candidate_id, probabilities in raw.items()
    }
    current = filled[CURRENT_SERVICE_ID]
    current_brier = mean_brier(eval_rows, current)

    results = []
    for spec in specs:
        probabilities = filled[spec.id]
        brier = mean_brier(eval_rows, probabilities)
        results.append(
            CandidateResult(
                spec=spec,
                setting=settings[spec.id],
                probabilities=probabilities,
                coverage=float(np.mean(~np.isnan(raw[spec.id]))),
                brier=brier,
                brier_difference=brier - current_brier,
                difference_interval=brier_difference_interval(
                    eval_rows, probabilities, current, samples=bootstrap_samples
                ),
                calibration_error=calibration_error(eval_rows, probabilities),
                alerts=count_alerts(eval_rows, probabilities),
                brier_by_lead={
                    lead: _brier_where(
                        eval_rows, probabilities, [r.lead_time_min == lead for r in eval_rows]
                    )
                    for lead in LEAD_TIMES_MIN
                },
                brier_by_route={
                    name: _brier_where(
                        eval_rows, probabilities, [r.route_name == name for r in eval_rows]
                    )
                    for name in ROUTE_NAMES
                },
            )
        )
    return ExperimentResult(period=period, rows=tuple(eval_rows), candidates=tuple(results))
