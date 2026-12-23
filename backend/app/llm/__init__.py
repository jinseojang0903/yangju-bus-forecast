"""Guardrailed LLM 계층(F08: 결과 설명, 자연어 조건 변환, 5단계 출력 검증기).

핵심 원칙(CLAUDE.md):
- LLM 은 숫자를 만들거나 고치지 않는다. 스냅샷의 계산 값만 읽는다.
- 5단계 출력 검사 중 하나라도 실패하거나, 3초 초과·장애·하루 300회 한도 초과 시
  즉시 고정 문구(fallback)로 대체한다.
- 이용자 질문 원문은 저장·로그하지 않는다.
"""

from app.llm.client import (
    DailyQuotaTracker,
    LlmClient,
    LlmLogStore,
    LlmProviderError,
    LlmRawResponse,
    LlmTimeoutError,
    OpenAICompatibleLlmClient,
)
from app.llm.explainer import SnapshotExplainer
from app.llm.query_parser import LlmQueryParser
from app.llm.validator import (
    ExplanationValidationResult,
    QueryValidationResult,
    validate_explanation,
    validate_parsed_query,
)

__all__ = [
    "DailyQuotaTracker",
    "ExplanationValidationResult",
    "LlmClient",
    "LlmLogStore",
    "LlmProviderError",
    "LlmRawResponse",
    "LlmTimeoutError",
    "LlmQueryParser",
    "OpenAICompatibleLlmClient",
    "QueryValidationResult",
    "SnapshotExplainer",
    "validate_explanation",
    "validate_parsed_query",
]
