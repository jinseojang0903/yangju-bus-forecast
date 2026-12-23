"""LLM 클라이언트 프로토콜, 일일 호출 한도 추적기, OpenAI 호환 HTTP 구현."""

import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

import httpx

from app.core.gbis_catalog import KST
from app.core.rules import LLM_LIMITS


class LlmError(Exception):
    """LLM 호출 실패 기본 예외."""

    error_code: str = "provider_error"


class LlmTimeoutError(LlmError):
    """응답이 제한 시간(3초)을 넘었다."""

    error_code = "provider_timeout"


class LlmProviderError(LlmError):
    """외부 LLM 서비스 오류 또는 잘못된 응답 형식."""

    def __init__(self, error_code: str = "provider_error") -> None:
        super().__init__(error_code)
        self.error_code = error_code


@dataclass(frozen=True)
class LlmRawResponse:
    """LLM 제공자의 원시 응답."""

    text: str
    model: str
    latency_ms: int


class LlmClient(Protocol):
    """JSON 응답을 반환하는 읽기 전용 LLM 클라이언트 인터페이스."""

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        timeout_sec: float = LLM_LIMITS.timeout_sec,
    ) -> LlmRawResponse: ...


class LlmLogStore(Protocol):
    """LLM 호출 감사 로그 저장소(DB `llm_log` 등)."""

    def save_llm_log(
        self,
        *,
        kind: str,
        forecast_group_id: UUID | None,
        model: str | None,
        latency_ms: int | None,
        checks: Mapping[str, bool] | None,
        is_fallback: bool,
        fallback_reason: str | None,
        error_code: str | None = None,
        query_hmac: str | None = None,
    ) -> None: ...


class DailyQuotaTracker:
    """KST 기준 하루 LLM 호출 상한(기본 300회)을 스레드 안전하게 강제한다."""

    def __init__(self, daily_limit: int = LLM_LIMITS.daily_call_limit) -> None:
        self._daily_limit = daily_limit
        self._lock = threading.Lock()
        self._day: date | None = None
        self._count = 0

    def try_acquire(self, now: datetime) -> bool:
        """오늘 호출 한도 안이면 1회를 차감하고 True, 초과면 False."""
        today = now.astimezone(KST).date()
        with self._lock:
            if self._day != today:
                self._day = today
                self._count = 0
            if self._count >= self._daily_limit:
                return False
            self._count += 1
            return True

    def count_for(self, now: datetime) -> int:
        today = now.astimezone(KST).date()
        with self._lock:
            return self._count if self._day == today else 0


class OpenAICompatibleLlmClient:
    """OpenAI 호환 Chat Completions API 클라이언트(JSON 모드, 엄격 타임아웃)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        http: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._http = http or httpx.Client()
        self._owns_http = http is None

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        timeout_sec: float = LLM_LIMITS.timeout_sec,
    ) -> LlmRawResponse:
        started = time.monotonic()
        try:
            response = self._http.post(
                self._endpoint,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self._model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=timeout_sec,
            )
        except httpx.TimeoutException as exc:
            raise LlmTimeoutError("timeout") from exc
        except httpx.HTTPError as exc:
            raise LlmProviderError("http_transport_error") from exc

        latency_ms = max(0, int((time.monotonic() - started) * 1000))
        if response.status_code >= 500:
            raise LlmProviderError(f"http_{response.status_code}")
        if response.status_code >= 400:
            raise LlmProviderError(f"http_{response.status_code}")

        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            model = str(payload.get("model") or self._model)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmProviderError("invalid_provider_payload") from exc

        if not isinstance(content, str):
            raise LlmProviderError("invalid_provider_content")
        return LlmRawResponse(text=content, model=model, latency_ms=latency_ms)
