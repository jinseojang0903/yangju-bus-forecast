"""평가 표(CSV) 읽기와 검사.

입력은 `python -m app.evaluation backtest --out` 의 CSV 또는 export.sql 의 결과다.
한 행은 운행편 × 선행시간이고, 유사 사례 검색(M2)의 결과 n·k 가 이미 들어 있다.
"""

import csv
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Final

from model_selection.protocol import LEAD_TIMES_MIN, ROUTE_NAMES

# 한국은 서머타임이 없다. 윈도우에 tzdata 를 따로 설치하지 않으려고 고정 시차를 쓴다.
KST: Final = timezone(timedelta(hours=9))

REQUIRED_COLUMNS: Final = (
    "trip_key",
    "service_date",
    "route_name",
    "lead_time_min",
    "reference_at",
    "seats",
    "headway_min",
    "status",
    "uncomputable_reason",
    "n",
    "k",
    "label",
    "rules_version",
    "label_rule_version",
)
_STATUS_OK: Final = "ok"
_STATUS_FEW_CASES: Final = "insufficient_cases"
_STATUS_MISSING_INPUT: Final = "missing_input"


class DatasetError(ValueError):
    """입력 표를 그대로 믿고 비교할 수 없는 경우. 메시지는 사용자에게 그대로 보여 준다."""


@dataclass(frozen=True)
class EvalRow:
    """운행편 × 선행시간 1행. 모든 후보가 같은 행을 쓴다."""

    trip_key: str
    service_date: date
    route_name: str
    lead_time_min: int
    reference_at: datetime  # 도착 L분 전 시점(KST)
    seats: int
    headway_min: float
    has_enough_cases: bool  # M2 가 확률을 낼 만큼 사례를 찾았는가
    case_count: int  # M2 의 n
    full_case_count: int  # M2 의 k
    label: int  # 1 = 도착 상태 0석

    @property
    def reference_minute(self) -> float:
        """기준 시각을 하루 중 분으로 바꾼 값."""
        moment = self.reference_at
        return moment.hour * 60 + moment.minute + moment.second / 60


@dataclass(frozen=True)
class Dataset:
    rows: tuple[EvalRow, ...]  # 날짜·기준 시각 순
    excluded_reasons: Mapping[str, int]  # 특징을 계산하지 못해 모든 후보에서 뺀 행 수
    rules_version: str
    label_rule_version: str


def _text(record: Mapping[str, str | None], column: str) -> str | None:
    """빈칸과 'null'(SQL 편집기 내보내기)은 값 없음으로 본다."""
    value = (record[column] or "").strip()
    return None if value == "" or value.lower() == "null" else value


def _required(record: Mapping[str, str | None], column: str) -> str:
    value = _text(record, column)
    if value is None:
        raise ValueError(f"{column} 값이 없다")
    return value


def _parse_reference_at(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("reference_at 에 시간대가 없다")
    return moment.astimezone(KST)


def _parse_label(record: Mapping[str, str | None]) -> int:
    label = int(_required(record, "label"))
    if label not in (0, 1):
        raise ValueError(f"label 은 0 또는 1 이어야 한다: {label}")
    return label


def _parse_row(record: Mapping[str, str | None], status: str) -> EvalRow:
    route_name = _required(record, "route_name")
    if route_name not in ROUTE_NAMES:
        raise ValueError(f"비교 대상이 아닌 노선: {route_name}")
    lead_time_min = int(_required(record, "lead_time_min"))
    if lead_time_min not in LEAD_TIMES_MIN:
        raise ValueError(f"비교 대상이 아닌 선행시간: {lead_time_min}")
    service_date = date.fromisoformat(_required(record, "service_date"))
    reference_at = _parse_reference_at(_required(record, "reference_at"))
    if reference_at.date() != service_date:
        raise ValueError("service_date 와 reference_at 의 날짜가 다르다")
    seats = int(_required(record, "seats"))
    headway_min = float(_required(record, "headway_min"))
    if seats < 0 or not 0 <= headway_min < float("inf"):
        raise ValueError("seats·headway_min 은 0 이상의 유한한 값이어야 한다")
    case_count = int(_required(record, "n"))
    full_case_count = int(_required(record, "k"))
    if not 0 <= full_case_count <= case_count or (status == _STATUS_OK and case_count == 0):
        raise ValueError(f"사례 수가 맞지 않는다: n={case_count}, k={full_case_count}")
    return EvalRow(
        trip_key=_required(record, "trip_key"),
        service_date=service_date,
        route_name=route_name,
        lead_time_min=lead_time_min,
        reference_at=reference_at,
        seats=seats,
        headway_min=headway_min,
        has_enough_cases=status == _STATUS_OK,
        case_count=case_count,
        full_case_count=full_case_count,
        label=_parse_label(record),
    )


def _single_version(versions: set[str], column: str) -> str:
    if len(versions) != 1:
        found = ", ".join(sorted(versions))
        raise DatasetError(f"{column} 이 여러 개 섞여 있다: {found}. 한 버전만 내보낸다")
    return next(iter(versions))


def load_dataset(path: Path) -> Dataset:
    """CSV 를 읽어 비교에 쓸 행과 뺀 행 수를 돌려준다.

    형식이 맞지 않거나, 같은 운행편·선행시간이 두 번 나오거나, 규칙 버전이 섞였으면 DatasetError.
    잘못된 행을 조용히 건너뛰면 후보마다 표본이 달라질 수 있어 그 자리에서 멈춘다.
    """
    rows: list[EvalRow] = []
    excluded: Counter[str] = Counter()
    rules_versions: set[str] = set()
    label_versions: set[str] = set()
    seen_keys: set[tuple[str, str]] = set()
    label_by_trip: dict[str, int] = {}

    with path.open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        missing = [name for name in REQUIRED_COLUMNS if name not in (reader.fieldnames or ())]
        if missing:
            raise DatasetError(f"필요한 열이 없다: {', '.join(missing)}")
        for record in reader:
            try:
                trip_key = _required(record, "trip_key")
                key = (trip_key, _required(record, "lead_time_min"))
                if key in seen_keys:
                    raise ValueError("같은 운행편·선행시간이 두 번 나온다")
                seen_keys.add(key)
                rules_versions.add(_required(record, "rules_version"))
                label_versions.add(_required(record, "label_rule_version"))
                if label_by_trip.setdefault(trip_key, _parse_label(record)) != _parse_label(record):
                    raise ValueError("한 운행편의 label 이 선행시간마다 다르다")

                status = _required(record, "status")
                if status == _STATUS_MISSING_INPUT:
                    excluded[_text(record, "uncomputable_reason") or "unknown"] += 1
                elif status in (_STATUS_OK, _STATUS_FEW_CASES):
                    rows.append(_parse_row(record, status))
                else:
                    raise ValueError(f"알 수 없는 status: {status}")
            except ValueError as exc:
                raise DatasetError(f"{reader.line_num}번째 줄: {exc}") from exc

    if not seen_keys:
        raise DatasetError("표에 행이 없다")
    rows.sort(key=lambda row: (row.service_date, row.reference_at, row.trip_key, row.lead_time_min))
    return Dataset(
        rows=tuple(rows),
        excluded_reasons=dict(excluded),
        rules_version=_single_version(rules_versions, "rules_version"),
        label_rule_version=_single_version(label_versions, "label_rule_version"),
    )
