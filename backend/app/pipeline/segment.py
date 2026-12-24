"""운행편(Trip)에서 구간 소요시간(segment_time)을 계산하는 순수 함수.

`0001_init.sql` 의 `segment_time_scope_chk` 규칙에 맞춰 덕현초교(잠실행) → 잠실 하차 정류장
한 쌍의 출발·도착 시각과 30분대 구간(`time_bin`)을 계산한다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from app.core.gbis_catalog import BOARD_STATION_ID
from app.core.rules import SEGMENT_TIME_RULE_VERSION, STATE_DEPARTED
from app.forecast.segment import time_bin_for
from app.labeling.trips import Trip

# 비정상 장시간 공백(4시간 초과)은 같은 운행편 구간 소요시간에서 제외한다.
MAX_SEGMENT_DURATION_SEC = 4 * 3600

# 0001_init.sql segment_time_scope_chk 허용 쌍: (route_id, from_station_id, to_station_id)
ALLOWED_SEGMENT_SCOPES: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("235000092", BOARD_STATION_ID, "123000611"),  # G1300 → 잠실광역환승센터
        ("235000123", BOARD_STATION_ID, "123000002"),  # 1306 → 잠실역.잠실대교남단(중)
    }
)


@dataclass(frozen=True)
class SegmentScope:
    route_id: str
    from_seq: int
    from_station_id: str
    to_seq: int
    to_station_id: str

    @property
    def is_allowed(self) -> bool:
        return (
            self.to_seq > self.from_seq
            and (self.route_id, self.from_station_id, self.to_station_id) in ALLOWED_SEGMENT_SCOPES
        )


@dataclass(frozen=True)
class SegmentTimeRow:
    trip_key: str
    route_id: str
    service_date: date
    time_bin: str
    from_seq: int
    from_station_id: str
    to_seq: int
    to_station_id: str
    depart_at: datetime
    arrive_at: datetime
    duration_sec: int
    is_trial: bool
    is_holiday: bool
    rule_version: str


def _depart_at_for_trip(trip: Trip, from_seq: int) -> datetime | None:
    """출발 정류장(from_seq)을 떠난 시각.

    1) from_seq 의 출발(stateCd=2) 기록이 있으면 그중 가장 늦은 시각.
    2) 출발 기록이 없으면 from_seq 에서 관측된 가장 늦은 시각.
    3) from_seq 기록 자체가 없으면 출발 시점을 확정할 수 없으므로 None.
    """
    at_from = [r for r in trip.records if r.station_seq == from_seq]
    if not at_from:
        return None
    departures = [r for r in at_from if r.state_cd == STATE_DEPARTED]
    chosen = departures[-1] if departures else at_from[-1]
    return chosen.collected_at


def _arrive_at_for_trip(trip: Trip, to_seq: int, depart_at: datetime) -> datetime | None:
    """출발 시각 이후 하차 정류장(to_seq 이상)에 처음 닿은 시각."""
    for record in trip.records:
        if record.collected_at > depart_at and record.station_seq >= to_seq:
            return record.collected_at
    return None


def compute_segment_times(
    trips: Sequence[Trip],
    scopes: Mapping[str, SegmentScope],
    *,
    rule_version: str = SEGMENT_TIME_RULE_VERSION,
) -> list[SegmentTimeRow]:
    """운행편 목록에서 허용된 구간(덕현초교→잠실) 소요시간 행을 계산한다."""
    rows: list[SegmentTimeRow] = []
    for trip in trips:
        scope = scopes.get(trip.route_id)
        if scope is None or not scope.is_allowed:
            continue
        depart_at = _depart_at_for_trip(trip, scope.from_seq)
        if depart_at is None:
            continue
        arrive_at = _arrive_at_for_trip(trip, scope.to_seq, depart_at)
        if arrive_at is None:
            continue
        duration_sec = int((arrive_at - depart_at).total_seconds())
        if duration_sec <= 0 or duration_sec > MAX_SEGMENT_DURATION_SEC:
            continue
        rows.append(
            SegmentTimeRow(
                trip_key=trip.trip_key,
                route_id=trip.route_id,
                service_date=trip.service_date,
                time_bin=time_bin_for(depart_at),
                from_seq=scope.from_seq,
                from_station_id=scope.from_station_id,
                to_seq=scope.to_seq,
                to_station_id=scope.to_station_id,
                depart_at=depart_at,
                arrive_at=arrive_at,
                duration_sec=duration_sec,
                is_trial=trip.is_trial,
                is_holiday=trip.is_holiday,
                rule_version=rule_version,
            )
        )
    return rows
