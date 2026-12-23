"""스냅샷과 설명(계약 4.4·4.5절, F02~F04, F08).

이용자 요청 경로에서 GBIS 를 부르지 않는다. 저장소(수집 데이터·가짜)와 10초 캐시로만 답한다.
설명은 `SnapshotExplainer` 가 5단계 검증과 타임아웃·한도 가드를 적용해 생성하며,
LLM 비활성·검증 실패·타임아웃·장애 시 고정 문구로 폴백한다.
"""

from datetime import datetime
from uuid import UUID

from app.core.errors import NotFoundError
from app.llm.explainer import FALLBACK_EXPLANATION_TEXT as FALLBACK_EXPLANATION_TEXT
from app.llm.explainer import SnapshotExplainer
from app.repositories.base import ForecastRepository, ScenarioSnapshotRepository
from app.schemas.snapshot import ExplanationResponse, SnapshotResponse
from app.services.cache import CacheBackend


class SnapshotService:
    def __init__(
        self,
        repository: ForecastRepository,
        cache: CacheBackend[SnapshotResponse | None],
        now: datetime,
        *,
        explainer: SnapshotExplainer | None = None,
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._now = now
        self._explainer = explainer or SnapshotExplainer(None)

    def _cache_ttl(self, snapshot: SnapshotResponse | None) -> float | None:
        """캐시 유지 시간 = min(TTL, nextRefreshAt − 지금).

        없는 정류장·목적지(None)는 캐시하지 않는다. nextRefreshAt 이 이미 지났으면 0(저장 안 함).
        """
        if snapshot is None:
            return None
        return (snapshot.next_refresh_at - self._now).total_seconds()

    def get_snapshot(
        self,
        station_id: str,
        destination_id: str,
        deadline: str | None,
        scenario: str | None,
    ) -> SnapshotResponse:
        """(정류장, 목적지, 마감)의 스냅샷. 정류장·목적지가 없으면 NotFoundError.

        scenario 는 경계에서 허용 목록 검증을 끝낸 값이고, FAKE_DATA=false 면 None 이다.
        """

        def compute() -> SnapshotResponse | None:
            if scenario is not None and isinstance(self._repository, ScenarioSnapshotRepository):
                return self._repository.get_scenario_snapshot(
                    station_id, destination_id, deadline, scenario
                )
            return self._repository.get_snapshot(station_id, destination_id, deadline)

        key = (station_id, destination_id, deadline, scenario)
        snapshot = self._cache.get_or_set(key, compute, self._cache_ttl)
        if snapshot is None:
            raise NotFoundError()
        return snapshot

    def get_explanation(self, snapshot_id: UUID) -> ExplanationResponse:
        """스냅샷 설명(LLM + 5단계 검증기, 실패 시 고정 문구 폴백). 스냅샷이 없으면 404."""
        snapshot = self._repository.find_snapshot(snapshot_id)
        if snapshot is None:
            raise NotFoundError()
        return self._explainer.explain(snapshot, self._now)
