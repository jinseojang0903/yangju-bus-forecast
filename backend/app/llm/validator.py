"""LLM 출력 5단계 검증기(CLAUDE.md 'LLM' 규칙 및 `llm_log.checks` 규격).

설명 출력 검사 5종:
1. json_format         : 정해진 JSON 형식(`{"text": str, "computedAt": str}`)
2. values_match        : 숫자·시각·장소·위험 방향·추천이 말한 그 노선의 스냅샷 값과 일치.
                         해석하지 못한 숫자나 낱말이 있으면 실패(app/llm/claims.py)
3. snapshot_time_match : JSON 의 `computedAt` == 스냅샷 `computed_at`
4. no_assertive_words  : '반드시·확실히·보장·무조건·장담' 등 단정 표현, '탈 수 있어요' 같은
                         탑승 약속 없음
5. max_three_sentences : 비어 있지 않고 3문장 이내

하나라도 False 이면 호출부는 즉시 고정 문구(fallback_reason="check_failed")로 대체한다.
"""

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from app.core.gbis_catalog import KST
from app.llm.claims import are_claims_supported, normalize_explanation, split_sentences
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

# 예보는 도착 때의 좌석 상태이고 탑승을 보장하지 않는다. '탈 수 있을지'처럼 묻는 말은 뺀다.
_BOARDING_PROMISE_RE = re.compile(r"(?:탈|타실|앉을|앉으실|탑승할|탑승하실)\s*수\s*있(?!을지|는지)")
_TIME_OF_DAY_RE = re.compile(TIME_OF_DAY_PATTERN)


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


def _check_snapshot_time_match(computed_at_raw: str, expected: datetime) -> bool:
    try:
        parsed = datetime.fromisoformat(computed_at_raw)
    except ValueError:
        return False
    if parsed.tzinfo is None:
        return False
    return parsed.astimezone(KST) == expected.astimezone(KST)


def _check_no_assertive_words(text: str) -> bool:
    return not (
        any(word in text for word in _BANNED_ASSERTIVE_WORDS) or _BOARDING_PROMISE_RE.search(text)
    )


def validate_explanation(raw_text: str, snapshot: SnapshotResponse) -> ExplanationValidationResult:
    """LLM 설명 응답 원문을 5단계 규칙으로 검사한다."""
    try:
        payload = json.loads(raw_text)
    except (ValueError, RecursionError):  # 지나치게 깊은 JSON 은 RecursionError 가 난다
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
    normalized = normalize_explanation(text, snapshot)
    sentence_count = len(split_sentences(normalized))

    checks = {
        "json_format": True,
        "values_match": are_claims_supported(normalized, snapshot),
        "snapshot_time_match": _check_snapshot_time_match(computed_at_raw, snapshot.computed_at),
        "no_assertive_words": _check_no_assertive_words(normalized),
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
