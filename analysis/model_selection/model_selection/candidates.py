"""비교 후보 M0~M4(docs/model-selection.md 2장). M5·M6 은 neural.py 에 있다.

모든 후보는 fit(지난 날의 행) → predict(그날의 행) 순서로 부른다. 확률을 내지 못한 행은 NaN 으로
돌려주고, 그 칸을 M0 값으로 채우는 일은 experiment 가 한다.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Protocol, Self

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from model_selection.dataset import EvalRow
from model_selection.protocol import LEAD_TIMES_MIN, RANDOM_SEED, ROUTE_NAMES

Setting = Mapping[str, float | int]


class Candidate(Protocol):
    def fit(self, rows: Sequence[EvalRow]) -> Self: ...

    def predict(self, rows: Sequence[EvalRow]) -> np.ndarray: ...


def _labels(rows: Sequence[EvalRow]) -> np.ndarray:
    return np.array([row.label for row in rows], dtype=int)


def build_features(rows: Sequence[EvalRow]) -> np.ndarray:
    """공통 입력(노선·선행시간·잔여석·앞차 간격·시각). 첫 노선과 첫 선행시간이 기준값이다."""
    return np.array(
        [
            [
                *(float(row.route_name == name) for name in ROUTE_NAMES[1:]),
                *(float(row.lead_time_min == lead) for lead in LEAD_TIMES_MIN[1:]),
                float(row.seats),
                row.headway_min,
                row.reference_minute,
            ]
            for row in rows
        ],
        dtype=float,
    )


class PastFullRate:
    """M0: 노선·선행시간별 과거 만차율. 지난 기록이 없는 조합은 전체 만차율을 쓴다."""

    def __init__(self) -> None:
        self._overall = float("nan")
        self._by_group: dict[tuple[str, int], float] = {}

    def fit(self, rows: Sequence[EvalRow]) -> Self:
        labels: dict[tuple[str, int], list[int]] = defaultdict(list)
        for row in rows:
            labels[(row.route_name, row.lead_time_min)].append(row.label)
        self._overall = float(np.mean(_labels(rows)))
        self._by_group = {group: float(np.mean(values)) for group, values in labels.items()}
        return self

    def predict(self, rows: Sequence[EvalRow]) -> np.ndarray:
        return np.array(
            [self._by_group.get((r.route_name, r.lead_time_min), self._overall) for r in rows]
        )


class CurrentSeats:
    """M1: 지금 0석이면 1, 아니면 0."""

    def fit(self, rows: Sequence[EvalRow]) -> Self:
        return self

    def predict(self, rows: Sequence[EvalRow]) -> np.ndarray:
        return np.array([float(row.seats == 0) for row in rows])


class SimilarCases:
    """M2: 서비스가 계산해 둔 유사 사례 비율(k ÷ n). 사례가 부족하면 확률을 내지 않는다.

    서비스 규칙대로 같은 날 앞선 운행과 06~09시 밖에 도착한 운행도 사례에 들어 있다.
    학습 모델(M3~M6)은 전날까지의 평가 시간대 운행만 본다.
    """

    def fit(self, rows: Sequence[EvalRow]) -> Self:
        return self

    def predict(self, rows: Sequence[EvalRow]) -> np.ndarray:
        return np.array(
            [r.full_case_count / r.case_count if r.has_enough_cases else np.nan for r in rows]
        )


class TrainedClassifier:
    """M3~M6: 학습하는 분류기(fit·predict_proba).

    학습 데이터의 정답이 한 종류뿐이면 학습하지 않고 그 값(0 또는 1)을 그대로 낸다.
    """

    def __init__(self, build_estimator: Callable[[Setting], object], setting: Setting) -> None:
        self._estimator = build_estimator(setting)
        self._constant: float | None = None

    def fit(self, rows: Sequence[EvalRow]) -> Self:
        labels = _labels(rows)
        self._constant = float(labels[0]) if len(np.unique(labels)) == 1 else None
        if self._constant is None:
            self._estimator.fit(build_features(rows), labels)
        return self

    def predict(self, rows: Sequence[EvalRow]) -> np.ndarray:
        if self._constant is not None:
            return np.full(len(rows), self._constant)
        return self._estimator.predict_proba(build_features(rows))[:, 1]


def _build_logistic(setting: Setting) -> object:
    return make_pipeline(
        StandardScaler(), LogisticRegression(alpha=setting["alpha"], max_iter=1000)
    )


def _build_boosting(setting: Setting) -> object:
    return HistGradientBoostingClassifier(
        learning_rate=0.05,
        max_iter=setting["max_iter"],
        min_samples_leaf=setting["min_samples_leaf"],
        max_leaf_nodes=8,
        # 자동 조기 종료는 학습 데이터를 무작위로 떼어 내므로 끈다.
        early_stopping=False,
        random_state=RANDOM_SEED,
    )


@dataclass(frozen=True)
class CandidateSpec:
    """후보 하나와 고를 수 있는 설정. 설정은 단순한 것부터 적는다(동점이면 앞의 것을 고른다)."""

    id: str
    name: str
    build: Callable[[Setting], Candidate]
    settings: tuple[Setting, ...] = ({},)
    is_trained: bool = False  # 판정 기준 2번의 비교 대상(M3~M6)인가


BASELINE_ID: Final = "M0"
CURRENT_SERVICE_ID: Final = "M2"

CANDIDATES: Final = (
    CandidateSpec(BASELINE_ID, "과거 평균 만차율", lambda _: PastFullRate()),
    CandidateSpec("M1", "현재 잔여석", lambda _: CurrentSeats()),
    CandidateSpec(CURRENT_SERVICE_ID, "유사 사례 검색(현재 서비스)", lambda _: SimilarCases()),
    CandidateSpec(
        "M3",
        "로지스틱 회귀",
        lambda setting: TrainedClassifier(_build_logistic, setting),
        settings=({"alpha": 10.0}, {"alpha": 1.0}, {"alpha": 0.1}),
        is_trained=True,
    ),
    CandidateSpec(
        "M4",
        "그래디언트 부스팅",
        lambda setting: TrainedClassifier(_build_boosting, setting),
        settings=(
            {"max_iter": 50, "min_samples_leaf": 20},
            {"max_iter": 50, "min_samples_leaf": 10},
            {"max_iter": 150, "min_samples_leaf": 20},
            {"max_iter": 150, "min_samples_leaf": 10},
        ),
        is_trained=True,
    ),
)
