"""결과를 docs/model-selection.md 6장에 옮길 마크다운으로 만든다. 운행편 단위 값은 넣지 않는다."""

import math
from collections.abc import Iterable, Sequence
from datetime import date

from model_selection.candidates import CandidateSpec
from model_selection.dataset import Dataset
from model_selection.decision import Verdict
from model_selection.experiment import CandidateResult, EvaluationPeriod, ExperimentResult
from model_selection.metrics import Interval
from model_selection.protocol import (
    LEAD_TIMES_MIN,
    MIN_EVAL_DAYS,
    MIN_EVAL_FULL_TRIPS,
    MIN_TRAIN_DAYS,
    OPTIONAL_CANDIDATES,
    ROUTE_NAMES,
)

NOT_AVAILABLE = "-"


def _score(value: float) -> str:
    return NOT_AVAILABLE if math.isnan(value) else f"{value:.4f}"


def _percent(value: float | None) -> str:
    return NOT_AVAILABLE if value is None else f"{value * 100:.1f}%"


def _difference(result: CandidateResult, interval: Interval | None) -> str:
    if interval is None:
        return f"{result.brier_difference:+.4f}"
    return f"{result.brier_difference:+.4f} ({interval.low:+.4f} ~ {interval.high:+.4f})"


def _days(days: Sequence[date]) -> str:
    return f"{days[0]} ~ {days[-1]} ({len(days)}일)" if days else "없음"


def _table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(cells) + " |" for cells in lines]


def _format_conditions(
    dataset: Dataset, period: EvaluationPeriod, environment: Sequence[str]
) -> list[str]:
    excluded = dataset.excluded_reasons
    excluded_text = ", ".join(f"{reason} {count}" for reason, count in sorted(excluded.items()))
    return [
        "## 실행 조건",
        "",
        f"- 학습에만 쓴 평일: {_days(period.warmup_days)}, 필요 {MIN_TRAIN_DAYS}일",
        f"- 평가한 평일: {_days(period.eval_days)}, 필요 {MIN_EVAL_DAYS}일",
        f"- 평가한 운행: {period.trip_count}건, 그중 만차 {period.full_trip_count}건"
        f"(필요 {MIN_EVAL_FULL_TRIPS}건)",
        f"- 종료 조건을 채운 뒤라 쓰지 않은 평일: {_days(period.unused_days)}",
        f"- 특징을 계산하지 못해 뺀 행: {sum(excluded.values())}개"
        + (f"({excluded_text})" if excluded else ""),
        f"- 규칙 버전: 예보 {dataset.rules_version}, 정답 {dataset.label_rule_version}",
        *(f"- {line}" for line in environment),
        "",
    ]


def _format_metrics(candidates: Sequence[CandidateResult]) -> list[str]:
    main = _table(
        (
            "ID",
            "방법",
            "Brier",
            "M2 와의 차이(95% 구간)",
            "보정 오차",
            "재현율 / 정밀도",
            "제공률",
        ),
        (
            (
                result.spec.id,
                result.spec.name,
                _score(result.brier),
                _difference(result, result.difference_interval),
                f"{result.calibration_error * 100:.1f}%p",
                f"{_percent(result.alerts.recall)} / {_percent(result.alerts.precision)}",
                _percent(result.coverage),
            )
            for result in candidates
        ),
    )
    breakdown = _table(
        ("ID", *(f"{lead}분 전" for lead in LEAD_TIMES_MIN), *ROUTE_NAMES),
        (
            (
                result.spec.id,
                *(_score(result.brier_by_lead[lead]) for lead in LEAD_TIMES_MIN),
                *(_score(result.brier_by_route[name]) for name in ROUTE_NAMES),
            )
            for result in candidates
        ),
    )
    settings = [
        f"- {result.spec.id}: "
        + ", ".join(f"{key}={value}" for key, value in result.setting.items())
        for result in candidates
        if result.setting
    ]
    return [
        "## 결과",
        "",
        "Brier 와 M2 와의 차이는 낮을수록 좋다. 확률을 내지 못한 행은 M0 값으로 채웠다.",
        "",
        *main,
        "",
        "### 선행시간별·노선별 Brier",
        "",
        *breakdown,
        "",
        "### 평가 시작 전 데이터로 고른 설정",
        "",
        *settings,
        "",
    ]


def _format_verdict(verdict: Verdict, specs: Sequence[CandidateSpec]) -> list[str]:
    headline = (
        "아직 판정하지 않는다."
        if verdict.free_best_id is None
        else f"이번에 비교한 후보 중 '무료 최선'은 {verdict.free_best_id} 다."
    )
    if verdict.should_withhold_probability:
        headline += " 단, 확률 공개는 미룬다."
    compared_ids = {spec.id for spec in specs}
    pending = ", ".join(
        f"{candidate_id} {name}"
        for candidate_id, name in OPTIONAL_CANDIDATES.items()
        if candidate_id not in compared_ids
    )
    return [
        "## 판정",
        "",
        f"**{headline}**",
        "",
        *(f"- {reason}" for reason in verdict.reasons),
        f"- 이번에 비교하지 않은 후보: {pending}. 모두 비교하기 전에는 최종 결정으로 쓰지 않는다.",
    ]


def format_report(
    dataset: Dataset,
    result: ExperimentResult,
    verdict: Verdict,
    environment: Sequence[str],
    specs: Sequence[CandidateSpec],
) -> str:
    """specs 는 이번에 비교하려고 고른 후보다. 평가를 시작하지 못했어도 넘긴다."""
    lines = [
        "# 만차 예보 모델 비교 결과",
        "",
        *_format_conditions(dataset, result.period, environment),
    ]
    if result.candidates:
        lines += _format_metrics(result.candidates)
    else:
        lines += ["## 결과", "", "학습용 평일이 모자라 아직 평가를 시작하지 않았다.", ""]
    lines += _format_verdict(verdict, specs)
    return "\n".join(lines) + "\n"
