"""스냅샷 기반 LLM 설명 생성기(F08) + 5단계 검증·안전 폴백."""

import json
import logging
from datetime import datetime

from app.core.gbis_catalog import KST
from app.core.rules import LLM_LIMITS
from app.llm.client import (
    DailyQuotaTracker,
    LlmClient,
    LlmLogStore,
    LlmProviderError,
    LlmTimeoutError,
)
from app.llm.validator import validate_explanation
from app.schemas.common import FallbackReason
from app.schemas.snapshot import ExplanationResponse, SnapshotResponse

logger = logging.getLogger(__name__)

FALLBACK_EXPLANATION_TEXT = (
    "지금은 자동 설명을 제공하지 않아요. 위의 위험 등급과 사례 수를 함께 확인해 주세요."
)

_SYSTEM_PROMPT = (
    "당신은 양주 광역버스 무좌석 위험 예보 안내 도우미입니다. "
    "제공된 스냅샷 JSON의 숫자·노선·정류장·시각만 그대로 사용해 한국어 3문장 이내로 설명하세요. "
    "새 숫자를 계산하거나 바꾸지 말고, '반드시·확실히·보장·무조건' 같은 단정 표현이나 "
    "'탈 수 있어요' 같은 약속을 쓰지 마세요. "
    # 아래는 출력 검사(app/llm/claims.py)가 어느 버스의 값인지 확인할 수 있게 하는 작성 규칙이다.
    "문장마다 노선 번호를 먼저 쓰고 그 노선의 값만 이어서 쓰세요. "
    "확률과 사례 수는 selectedLeadTimeMin 예보의 값만 쓰세요. "
    "숫자는 '75%', '24회 중 18회', '08:30'처럼 아라비아 숫자로 쓰세요. "
    "좌석은 '지금 3석 남아 있어요'처럼 숫자로만 말하고, '자리가 있어요'라고 쓰지 마세요. "
    "'않다·없다·아니다' 같은 부정문을 피하고, '위험이 높아요·낮아요', '추천해요', "
    "'마감 안에 도착해요' 같은 쉬운 표현을 쓰세요. "
    "스냅샷에 없는 원인·장소·전망·주의 사항은 쓰지 마세요. "
    '출력은 {"computedAt": "<스냅샷 computedAt 원문>", "text": "<설명>"} JSON 객체만 반환하세요.'
)


class SnapshotExplainer:
    def __init__(
        self,
        client: LlmClient | None,
        *,
        quota: DailyQuotaTracker | None = None,
        log_store: LlmLogStore | None = None,
        timeout_sec: float = LLM_LIMITS.timeout_sec,
    ) -> None:
        self._client = client
        self._quota = quota or DailyQuotaTracker()
        self._log_store = log_store
        self._timeout_sec = timeout_sec

    def explain(self, snapshot: SnapshotResponse, now: datetime) -> ExplanationResponse:
        if self._client is None:
            return self._fallback(snapshot, "llm_disabled")

        if not self._quota.try_acquire(now):
            self._record_log(
                snapshot,
                model=None,
                latency_ms=0,
                checks=None,
                is_fallback=True,
                fallback_reason="daily_limit",
            )
            return self._fallback(snapshot, "daily_limit")

        user_prompt = json.dumps(
            snapshot.model_dump(mode="json", by_alias=True),
            ensure_ascii=False,
        )
        try:
            raw = self._client.complete_json(
                _SYSTEM_PROMPT, user_prompt, timeout_sec=self._timeout_sec
            )
        except LlmTimeoutError:
            self._record_log(
                snapshot,
                model=None,
                latency_ms=int(self._timeout_sec * 1000),
                checks=None,
                is_fallback=True,
                fallback_reason="timeout",
                error_code="provider_timeout",
            )
            return self._fallback(snapshot, "timeout")
        except LlmProviderError as exc:
            self._record_log(
                snapshot,
                model=None,
                latency_ms=None,
                checks=None,
                is_fallback=True,
                fallback_reason="error",
                error_code=exc.error_code,
            )
            return self._fallback(snapshot, "error")
        except Exception as exc:
            logger.warning("llm_explanation_unexpected error=%s", type(exc).__name__)
            self._record_log(
                snapshot,
                model=None,
                latency_ms=None,
                checks=None,
                is_fallback=True,
                fallback_reason="error",
                error_code="unexpected_error",
            )
            return self._fallback(snapshot, "error")

        if raw.latency_ms > int(self._timeout_sec * 1000):
            self._record_log(
                snapshot,
                model=raw.model,
                latency_ms=raw.latency_ms,
                checks=None,
                is_fallback=True,
                fallback_reason="timeout",
                error_code="latency_exceeded",
            )
            return self._fallback(snapshot, "timeout")

        validation = validate_explanation(raw.text, snapshot)
        if not validation.passed or validation.text is None:
            self._record_log(
                snapshot,
                model=raw.model,
                latency_ms=raw.latency_ms,
                checks=validation.checks,
                is_fallback=True,
                fallback_reason="check_failed",
            )
            return self._fallback(snapshot, "check_failed")

        self._record_log(
            snapshot,
            model=raw.model,
            latency_ms=raw.latency_ms,
            checks=validation.checks,
            is_fallback=False,
            fallback_reason=None,
        )
        return ExplanationResponse(
            snapshot_id=snapshot.snapshot_id,
            computed_at=snapshot.computed_at.astimezone(KST),
            source="llm",
            fallback_reason=None,
            text=validation.text,
        )

    @staticmethod
    def _fallback(snapshot: SnapshotResponse, reason: FallbackReason) -> ExplanationResponse:
        return ExplanationResponse(
            snapshot_id=snapshot.snapshot_id,
            computed_at=snapshot.computed_at,
            source="fallback",
            fallback_reason=reason,
            text=FALLBACK_EXPLANATION_TEXT,
        )

    def _record_log(
        self,
        snapshot: SnapshotResponse,
        *,
        model: str | None,
        latency_ms: int | None,
        checks: dict[str, bool] | None,
        is_fallback: bool,
        fallback_reason: FallbackReason | None,
        error_code: str | None = None,
    ) -> None:
        if self._log_store is None:
            return
        try:
            self._log_store.save_llm_log(
                kind="explanation",
                forecast_group_id=snapshot.snapshot_id,
                model=model,
                latency_ms=latency_ms,
                checks=checks,
                is_fallback=is_fallback,
                fallback_reason=fallback_reason,
                error_code=error_code,
            )
        except Exception as exc:  # 감사 로그 실패가 응답을 깨면 안 된다
            logger.warning("llm_log_write_failed error=%s", type(exc).__name__)
