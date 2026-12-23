"""자연어 질문 → 조회 조건(계약 4.6절, F08).

질문 원문은 저장·로그하지 않는다. LLM 이 비활성(LLM_API_KEY 없음)이면 unavailable 을 돌려준다.
"""

from datetime import datetime

from app.core.gbis_catalog import KST
from app.llm.query_parser import UNAVAILABLE_MESSAGE as UNAVAILABLE_MESSAGE
from app.llm.query_parser import LlmQueryParser
from app.schemas.parse_query import ParsedQuery, ParseQueryResponse


class ParseQueryService:
    def __init__(
        self,
        parser: LlmQueryParser | None = None,
        now: datetime | None = None,
    ) -> None:
        self._parser = parser
        self._now = now or datetime.now(KST)

    def parse(self, text: str) -> ParseQueryResponse:
        if self._parser is None:
            return ParseQueryResponse(
                status="unavailable",
                fallback_reason="llm_disabled",
                query=ParsedQuery(station=None, destination=None, deadline=None),
                message=UNAVAILABLE_MESSAGE,
            )
        return self._parser.parse(text, self._now)
