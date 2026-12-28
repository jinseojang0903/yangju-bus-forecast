"""비교 지표(docs/model-selection.md 4장). 확률과 정답 배열만 받는 순수 함수."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from model_selection.dataset import EvalRow
from model_selection.protocol import (
    ALERT_PROBABILITY_MIN,
    BOOTSTRAP_SAMPLES,
    CALIBRATION_BINS,
    CONFIDENCE_LEVEL,
    RANDOM_SEED,
)

# 평균으로 만든 확률이 0.6999999… 가 되어 앞 구간으로 떨어지지 않게 더하는 값.
_BIN_EDGE_TOLERANCE = 1e-9


@dataclass(frozen=True)
class AlertCounts:
    """경보(확률 70% 이상)와 정답의 건수."""

    true_alerts: int
    false_alerts: int
    missed: int

    @property
    def recall(self) -> float | None:
        actual = self.true_alerts + self.missed
        return self.true_alerts / actual if actual else None

    @property
    def precision(self) -> float | None:
        alerted = self.true_alerts + self.false_alerts
        return self.true_alerts / alerted if alerted else None


@dataclass(frozen=True)
class Interval:
    low: float
    high: float


def brier_by_trip(rows: Sequence[EvalRow], probabilities: np.ndarray) -> dict[str, float]:
    """운행마다 선행시간별 제곱 오차를 평균한 값. 운행마다 같은 무게로 세려는 것이다."""
    errors: dict[str, list[float]] = {}
    for row, probability in zip(rows, probabilities, strict=True):
        errors.setdefault(row.trip_key, []).append((float(probability) - row.label) ** 2)
    return {trip_key: float(np.mean(values)) for trip_key, values in errors.items()}


def mean_brier(rows: Sequence[EvalRow], probabilities: np.ndarray) -> float:
    """주 지표: 운행별 Brier 의 평균."""
    return float(np.mean(list(brier_by_trip(rows, probabilities).values())))


def calibration_error(rows: Sequence[EvalRow], probabilities: np.ndarray) -> float:
    """ECE: 확률 10구간마다 |평균 확률 − 실제 만차율| 을 행 수로 가중 평균한다(0~1)."""
    labels = np.array([row.label for row in rows], dtype=float)
    scaled = np.asarray(probabilities) * CALIBRATION_BINS + _BIN_EDGE_TOLERANCE
    bins = np.minimum(scaled.astype(int), CALIBRATION_BINS - 1)
    gaps = [
        np.sum(bins == index)
        * abs(np.mean(probabilities[bins == index]) - np.mean(labels[bins == index]))
        for index in np.unique(bins)
    ]
    return float(np.sum(gaps) / len(rows))


def count_alerts(rows: Sequence[EvalRow], probabilities: np.ndarray) -> AlertCounts:
    labels = np.array([row.label for row in rows], dtype=bool)
    alerts = np.asarray(probabilities) >= ALERT_PROBABILITY_MIN
    return AlertCounts(
        true_alerts=int(np.sum(alerts & labels)),
        false_alerts=int(np.sum(alerts & ~labels)),
        missed=int(np.sum(~alerts & labels)),
    )


def brier_difference_interval(
    rows: Sequence[EvalRow],
    probabilities: np.ndarray,
    reference_probabilities: np.ndarray,
    *,
    samples: int = BOOTSTRAP_SAMPLES,
) -> Interval | None:
    """mean_brier(후보) − mean_brier(기준)의 신뢰구간. 음수면 후보가 더 낫다.

    같은 날 버스끼리는 서로 비슷하므로 운행이 아니라 날짜를 다시 뽑는다.
    날짜가 하루뿐이면 구간을 낼 수 없어 None.
    """
    candidate = brier_by_trip(rows, probabilities)
    reference = brier_by_trip(rows, reference_probabilities)
    day_by_trip = {row.trip_key: row.service_date for row in rows}
    days = sorted(set(day_by_trip.values()))
    if len(days) < 2:
        return None
    day_index = {day: index for index, day in enumerate(days)}
    sums = np.zeros(len(days))
    counts = np.zeros(len(days))
    for trip_key, score in candidate.items():
        index = day_index[day_by_trip[trip_key]]
        sums[index] += score - reference[trip_key]
        counts[index] += 1

    picked = np.random.default_rng(RANDOM_SEED).integers(len(days), size=(samples, len(days)))
    differences = sums[picked].sum(axis=1) / counts[picked].sum(axis=1)
    tail = (1 - CONFIDENCE_LEVEL) / 2
    low, high = np.quantile(differences, [tail, 1 - tail])
    return Interval(low=float(low), high=float(high))
