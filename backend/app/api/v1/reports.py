"""GET /reports/summary(F10: 30분대 무좌석 도착 현황 + 백테스트 비교)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_report_service, limit_default_get
from app.api.responses import error_responses
from app.schemas.reports import ReportSummaryResponse
from app.services.reports import ReportService

router = APIRouter(tags=["reports"], dependencies=[Depends(limit_default_get)])


@router.get(
    "/reports/summary",
    response_model=ReportSummaryResponse,
    responses=error_responses(429, 500),
    summary="30분대 무좌석 도착 현황 및 백테스트 비교 리포트",
)
def get_report_summary(
    service: Annotated[ReportService, Depends(get_report_service)],
) -> ReportSummaryResponse:
    """노선·30분대별 무좌석 도착 비율과 단순 기준(방법 A) vs 사례 검색(방법 B) 비교."""
    return service.get_summary()
