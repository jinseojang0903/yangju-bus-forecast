"""예보 저장소 인터페이스.

운영 저장소(`ForecastRepository`)는 개발·시연 전용 `scenario` 파라미터를 받지 않는다.
가짜 시나리오 조회가 필요한 저장소(`FakeRepository`)만 `ScenarioSnapshotRepository` 를
함께 구현한다.
"""

from typing import Protocol, runtime_checkable
from uuid import UUID

from app.schemas.snapshot import SnapshotResponse
from app.schemas.stations import StationItem, StationRoutesResponse


class ForecastRepository(Protocol):
    def list_stations(self) -> list[StationItem]:
        """출발 정류장 목록."""
        ...

    def get_station_routes(self, station_id: str) -> StationRoutesResponse | None:
        """정류장의 목적지·노선. 정류장이 없으면 None."""
        ...

    def get_snapshot(
        self,
        station_id: str,
        destination_id: str,
        deadline: str | None,
    ) -> SnapshotResponse | None:
        """(정류장, 목적지, 마감)의 지금 스냅샷. 정류장·목적지가 없으면 None."""
        ...

    def find_snapshot(self, snapshot_id: UUID) -> SnapshotResponse | None:
        """저장된 스냅샷. 없거나 만료됐으면 None."""
        ...


@runtime_checkable
class ScenarioSnapshotRepository(ForecastRepository, Protocol):
    """개발·시연 시나리오 조회를 지원하는 저장소(FAKE_DATA=true 전용)."""

    def get_scenario_snapshot(
        self,
        station_id: str,
        destination_id: str,
        deadline: str | None,
        scenario: str,
    ) -> SnapshotResponse | None:
        """지정한 시나리오 이름의 정적 스냅샷. 정류장·목적지가 없으면 None."""
        ...
