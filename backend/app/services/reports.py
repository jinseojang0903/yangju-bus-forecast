"""무좌석 도착 현황 및 백테스트 리포트 서비스(F10)."""

from app.repositories.reports import ReportRepository
from app.schemas.reports import ReportSummaryResponse


class ReportService:
    def __init__(self, repository: ReportRepository) -> None:
        self._repository = repository

    def get_summary(self) -> ReportSummaryResponse:
        return self._repository.get_summary()
