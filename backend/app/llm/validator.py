"""LLM 출력 5단계 검증기(CLAUDE.md 'LLM' 규칙 및 `llm_log.checks` 규격).

설명 출력 검사 5종:
1. json_format         : 정해진 JSON 형식(`{"text": str, "computedAt": str}`)
2. values_match        : 텍스트 안의 확률(%), 사례 수(n회 중 k회), 잔여석(N석),
                         시각(HH:MM), 노선명이 스냅샷의 실제 값과 모두 일치
3. snapshot_time_match : JSON 의 `computedAt` == 스냅샷 `computed_at`
4. no_assertive_words  : '반드시·확실히·보장·무조건·장담' 등 단정 표현 없음
5. max_three_sentences : 비어 있지 않고 3문장 이내

하나라도 False 이면 호출부는 즉시 고정 문구(fallback_reason="check_failed")로 대체한다.
"""

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from app.core.gbis_catalog import KST
from app.schemas.common import TIME_OF_DAY_PATTERN
from app.schemas.parse_query import ParsedQuery
from app.schemas.snapshot import SnapshotResponse

_BANNED_ASSERTIVE_WORDS: tuple[str, ...] = (
    "반드시",
    "확실히",
    "확실하게",
    "확실합니다",
    "보장",
    "무조건",
    "틀림없이",
    "장담",
    "꼭 탈 수",
    "100% 탈 수",
)

_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_CASES_RE = re.compile(r"(\d+)\s*회\s*중\s*(\d+)\s*회")
_SEATS_RE = re.compile(r"(\d+)\s*석")
_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_ROUTE_RE = re.compile(r"(?<![A-Za-z0-9])(G\d{3,4}|P\d{4}|\d{4})(?![A-Za-z0-9])")
_TIME_OF_DAY_RE = re.compile(TIME_OF_DAY_PATTERN)
# 소수점(예: 75.5)이 아닌 문장 종결 부호(. ! ? 。)로 문장 수를 센다.
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)[.!?。]+(?:\s+|$)")


@dataclass(frozen=True)
class ExplanationValidationResult:
    passed: bool
    text: str | None
    checks: dict[str, bool]


@dataclass(frozen=True)
class QueryValidationResult:
    passed: bool
    status: str | None  # "parsed" | "need_more"
    query: ParsedQuery | None
    message: str | None
    checks: dict[str, bool]


def _allowed_snapshot_values(
    snapshot: SnapshotResponse,
) -> tuple[set[str], set[tuple[int, int]], set[int], set[str], set[str]]:
    """스냅샷에서 LLM 이 인용할 수 있는 수치·시각·노선 집합을 추출한다."""
    percents: set[str] = set()
    case_pairs: set[tuple[int, int]] = set()
    seats: set[int] = {0}  # "0석"은 도메인 개념어('0석 위험', '도착 시 0석')로 항상 허용
    times: set[str] = set()
    routes: set[str] = set()

    def add_time(moment: datetime | None) -> None:
        if moment is not None:
            local = moment.astimezone(KST)
            times.add(local.strftime("%H:%M"))
            times.add(f"{local.hour}:{local.minute:02d}")

    def add_percent(prob: float | None) -> None:
        if prob is None:
            return
        pct = prob * 100
        percents.add(f"{pct:.0f}")
        percents.add(f"{pct:.1f}".rstrip("0").rstrip("."))
        percents.add(f"{round(pct)}")

    add_time(snapshot.computed_at)
    add_time(snapshot.data_updated_at)
    add_time(snapshot.service.next_forecast_start_at)
    if snapshot.deadline:
        times.add(snapshot.deadline)
        hour_str, minute_str = snapshot.deadline.split(":")
        times.add(f"{int(hour_str)}:{minute_str}")

    for bus in snapshot.buses:
        routes.add(bus.route_name)
        add_time(bus.station_arrival_at)
        add_time(bus.seats_updated_at)
        if bus.current_seats is not None:
            seats.add(bus.current_seats)
        for forecast in bus.forecasts:
            add_time(forecast.issued_at)
            add_percent(forecast.no_seat_probability)
            if forecast.n is not None and forecast.k is not None:
                case_pairs.add((forecast.n, forecast.k))
            if forecast.inputs.seats is not None:
                seats.add(forecast.inputs.seats)

    for candidate in snapshot.alternatives.candidates:
        routes.add(candidate.route_name)
        add_time(candidate.station_arrival_at)
        add_time(candidate.destination_arrival_at)
        add_percent(candidate.no_seat_probability)

    return percents, case_pairs, seats, times, routes


def _check_values_match(text: str, snapshot: SnapshotResponse) -> bool:
    percents, case_pairs, seats, times, routes = _allowed_snapshot_values(snapshot)

    for match in _PERCENT_RE.finditer(text):
        normalized = (
            match.group(1).rstrip("0").rstrip(".") if "." in match.group(1) else match.group(1)
        )
        if normalized not in percents:
            return False

    for match in _CASES_RE.finditer(text):
        pair = (int(match.group(1)), int(match.group(2)))
        if pair not in case_pairs:
            return False

    for match in _SEATS_RE.finditer(text):
        if int(match.group(1)) not in seats:
            return False

    for match in _TIME_RE.finditer(text):
        hm = f"{int(match.group(1)):02d}:{match.group(2)}"
        if hm not in times:
            return False

    for match in _ROUTE_RE.finditer(text):
        if match.group(1) not in routes:
            return False

    return True


def _check_snapshot_time_match(computed_at_raw: str, expected: datetime) -> bool:
    try:
        parsed = datetime.fromisoformat(computed_at_raw)
    except ValueError:
        return False
    if parsed.tzinfo is None:
        return False
    return parsed.astimezone(KST) == expected.astimezone(KST)


def _check_no_assertive_words(text: str) -> bool:
    return not any(word in text for word in _BANNED_ASSERTIVE_WORDS)


def _count_sentences(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        return 0
    parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(stripped) if part.strip()]
    return len(parts)


def validate_explanation(raw_text: str, snapshot: SnapshotResponse) -> ExplanationValidationResult:
    """LLM 설명 응답 원문을 5단계 규칙으로 검사한다."""
    try:
        payload = json.loads(raw_text)
    except ValueError:
        return ExplanationValidationResult(
            passed=False,
            text=None,
            checks={
                "json_format": False,
                "values_match": False,
                "snapshot_time_match": False,
                "no_assertive_words": False,
                "max_three_sentences": False,
            },
        )

    is_valid_json = (
        isinstance(payload, dict)
        and isinstance(payload.get("text"), str)
        and bool(payload["text"].strip())
        and isinstance(payload.get("computedAt"), str)
    )
    if not is_valid_json:
        return ExplanationValidationResult(
            passed=False,
            text=None,
            checks={
                "json_format": False,
                "values_match": False,
                "snapshot_time_match": False,
                "no_assertive_words": False,
                "max_three_sentences": False,
            },
        )

    text = payload["text"].strip()
    computed_at_raw = payload["computedAt"].strip()
    sentence_count = _count_sentences(text)

    checks = {
        "json_format": True,
        "values_match": _check_values_match(text, snapshot),
        "snapshot_time_match": _check_snapshot_time_match(computed_at_raw, snapshot.computed_at),
        "no_assertive_words": _check_no_assertive_words(text),
        "max_three_sentences": 1 <= sentence_count <= 3,
    }
    passed = all(checks.values())
    return ExplanationValidationResult(passed=passed, text=text if passed else None, checks=checks)


def validate_parsed_query(
    raw_text: str,
    *,
    valid_station_ids: Collection[str],
    valid_destination_ids: Collection[str],
) -> QueryValidationResult:
    """POST /parse-query LLM JSON 응답을 허용 카탈로그 기준으로 검증한다."""
    try:
        payload = json.loads(raw_text)
    except ValueError:
        return QueryValidationResult(
            passed=False,
            status=None,
            query=None,
            message=None,
            checks={"json_format": False, "catalog_match": False},
        )

    if not isinstance(payload, dict):
        return QueryValidationResult(
            passed=False,
            status=None,
            query=None,
            message=None,
            checks={"json_format": False, "catalog_match": False},
        )

    status = payload.get("status")
    query_obj = payload.get("query")
    message = payload.get("message")
    if (
        status not in ("parsed", "need_more")
        or not isinstance(query_obj, dict)
        or not isinstance(message, str)
        or not message.strip()
    ):
        return QueryValidationResult(
            passed=False,
            status=None,
            query=None,
            message=None,
            checks={"json_format": False, "catalog_match": False},
        )

    station = query_obj.get("station")
    destination = query_obj.get("destination")
    deadline = query_obj.get("deadline")

    station_ok = station is None or (isinstance(station, str) and station in valid_station_ids)
    dest_ok = destination is None or (
        isinstance(destination, str) and destination in valid_destination_ids
    )
    deadline_ok = deadline is None or (
        isinstance(deadline, str) and bool(_TIME_OF_DAY_RE.fullmatch(deadline))
    )
    # parsed 인데 정류장·목적지 중 하나라도 없으면 계약 위반이므로 실패 처리
    completeness_ok = status != "parsed" or (station is not None and destination is not None)
    catalog_ok = station_ok and dest_ok and deadline_ok and completeness_ok

    checks = {"json_format": True, "catalog_match": catalog_ok}
    if not catalog_ok:
        return QueryValidationResult(
            passed=False, status=None, query=None, message=None, checks=checks
        )

    return QueryValidationResult(
        passed=True,
        status=status,
        query=ParsedQuery(station=station, destination=destination, deadline=deadline),
        message=message.strip(),
        checks=checks,
    )
