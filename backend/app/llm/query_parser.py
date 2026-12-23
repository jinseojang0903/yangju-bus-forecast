"""자연어 질문 → 조회 조건 변환(POST /parse-query, F08).

이용자 질문 원문은 저장·로그하지 않는다. `query_hmac_key` 가 설정된 경우에만
반복 질문 집계용 HMAC-SHA256 을 감사 로그에 남긴다.
"""

import hashlib
import hmac
import json
import logging
from datetime import datetime

from app.core.rules import LLM_LIMITS
from app.llm.client import (
    DailyQuotaTracker,
    LlmClient,
    LlmLogStore,
    LlmProviderError,
    LlmTimeoutError,
)
from app.llm.validator import validate_parsed_query
from app.schemas.common import FallbackReason
from app.schemas.parse_query import ParsedQuery, ParseQueryResponse

logger = logging.getLogger(__name__)

UNAVAILABLE_MESSAGE = "지금은 질문으로 조회할 수 없어요. 정류장과 목적지를 직접 골라 주세요."

_SYSTEM_PROMPT = (
    "당신은 양주 광역버스 만차 예보의 조회 조건 변환기입니다. "
    "제공된 지원 정류장·목적지 목록에 있는 코드만 골라 JSON 으로 답하세요. "
    "목록에 없거나 불분명한 항목은 null 로 두고 status 를 need_more 로 하세요. "
    '출력 형식: {"status": "parsed" | "need_more", '
    '"query": {"station": "<stationId 또는 null>", "destination": "<destinationId 또는 null>", '
    '"deadline": "<HH:MM 또는 null>"}, "message": "<한국어 안내 1문장>"}'
)


def compute_query_hmac(text: str, key: str) -> str | None:
    """질문 원문의 HMAC-SHA256(소문자 64자). 키가 비어 있으면 None."""
    if not key:
        return None
    return hmac.new(key.encode("utf-8"), text.encode("utf-8"), hashlib.sha256).hexdigest()


class LlmQueryParser:
    def __init__(
        self,
        client: LlmClient | None,
        *,
        stations: list[dict[str, str]],
        destinations: list[dict[str, str]],
        quota: DailyQuotaTracker | None = None,
        log_store: LlmLogStore | None = None,
        query_hmac_key: str = "",
        timeout_sec: float = LLM_LIMITS.timeout_sec,
    ) -> None:
        self._client = client
        self._stations = stations
        self._destinations = destinations
        self._station_ids = {s["stationId"] for s in stations}
        self._destination_ids = {d["destinationId"] for d in destinations}
        self._quota = quota or DailyQuotaTracker()
        self._log_store = log_store
        self._query_hmac_key = query_hmac_key
        self._timeout_sec = timeout_sec

    def parse(self, text: str, now: datetime) -> ParseQueryResponse:
        if self._client is None:
            return self._unavailable("llm_disabled")

        q_hmac = compute_query_hmac(text, self._query_hmac_key)
        if not self._quota.try_acquire(now):
            self._record_log(
                model=None,
                latency_ms=0,
                checks=None,
                is_fallback=True,
                fallback_reason="daily_limit",
                query_hmac=q_hmac,
            )
            return self._unavailable("daily_limit")

        user_prompt = json.dumps(
            {
                "stations": self._stations,
                "destinations": self._destinations,
                "question": text,
            },
            ensure_ascii=False,
        )
        try:
            raw = self._client.complete_json(
                _SYSTEM_PROMPT, user_prompt, timeout_sec=self._timeout_sec
            )
        except LlmTimeoutError:
            self._record_log(
                model=None,
                latency_ms=int(self._timeout_sec * 1000),
                checks=None,
                is_fallback=True,
                fallback_reason="timeout",
                error_code="provider_timeout",
                query_hmac=q_hmac,
            )
            return self._unavailable("timeout")
        except LlmProviderError as exc:
            self._record_log(
                model=None,
                latency_ms=None,
                checks=None,
                is_fallback=True,
                fallback_reason="error",
                error_code=exc.error_code,
                query_hmac=q_hmac,
            )
            return self._unavailable("error")
        except Exception as exc:
            logger.warning("llm_parse_query_unexpected error=%s", type(exc).__name__)
            self._record_log(
                model=None,
                latency_ms=None,
                checks=None,
                is_fallback=True,
                fallback_reason="error",
                error_code="unexpected_error",
                query_hmac=q_hmac,
            )
            return self._unavailable("error")

        if raw.latency_ms > int(self._timeout_sec * 1000):
            self._record_log(
                model=raw.model,
                latency_ms=raw.latency_ms,
                checks=None,
                is_fallback=True,
                fallback_reason="timeout",
                error_code="latency_exceeded",
                query_hmac=q_hmac,
            )
            return self._unavailable("timeout")

        validation = validate_parsed_query(
            raw.text,
            valid_station_ids=self._station_ids,
            valid_destination_ids=self._destination_ids,
        )
        if (
            not validation.passed
            or validation.status is None
            or validation.query is None
            or validation.message is None
        ):
            self._record_log(
                model=raw.model,
                latency_ms=raw.latency_ms,
                checks=validation.checks,
                is_fallback=True,
                fallback_reason="check_failed",
                query_hmac=q_hmac,
            )
            return self._unavailable("check_failed")

        self._record_log(
            model=raw.model,
            latency_ms=raw.latency_ms,
            checks=validation.checks,
            is_fallback=False,
            fallback_reason=None,
            query_hmac=q_hmac,
        )
        return ParseQueryResponse(
            status=validation.status,  # type: ignore[arg-type]
            fallback_reason=None,
            query=validation.query,
            message=validation.message,
        )

    @staticmethod
    def _unavailable(reason: FallbackReason) -> ParseQueryResponse:
        return ParseQueryResponse(
            status="unavailable",
            fallback_reason=reason,
            query=ParsedQuery(station=None, destination=None, deadline=None),
            message=UNAVAILABLE_MESSAGE,
        )

    def _record_log(
        self,
        *,
        model: str | None,
        latency_ms: int | None,
        checks: dict[str, bool] | None,
        is_fallback: bool,
        fallback_reason: FallbackReason | None,
        error_code: str | None = None,
        query_hmac: str | None = None,
    ) -> None:
        if self._log_store is None:
            return
        try:
            self._log_store.save_llm_log(
                kind="parse_query",
                forecast_group_id=None,
                model=model,
                latency_ms=latency_ms,
                checks=checks,
                is_fallback=is_fallback,
                fallback_reason=fallback_reason,
                error_code=error_code,
                query_hmac=query_hmac,
            )
        except Exception as exc:
            logger.warning("llm_log_write_failed error=%s", type(exc).__name__)
