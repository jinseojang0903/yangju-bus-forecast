"""데모 배포용 노선 지도 샘플 저장소(DEMO_ROUTE_MAP=true 전용).

Vercel·Docker 데모 환경처럼 `data/collected` 수집 파일이 없을 때도
G1300·1306 노선 지도(정류장 좌표, 회차 구간, 접근 중 차량 잔여석)를 정상 시연하기 위해 쓴다.
실제 수집 파일이 존재하면 `FallbackRoutePositionRepository` 가 실제 파일을 우선 사용한다.
"""

from datetime import date, datetime, time

from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_1306, ROUTE_G1300
from app.labeling.records import PositionRecord
from app.repositories.route_positions import (
    LatestPositions,
    RoutePositionStore,
    RouteStation,
    RouteStations,
)

_G1300_ID = str(ROUTE_G1300.route_id)
_R1306_ID = str(ROUTE_1306.route_id)

_DEMO_STATIONS: dict[str, RouteStations] = {
    _G1300_ID: RouteStations(
        turn_seq=6,
        stations=(
            RouteStation(1, "235000101", "양주덕정차고지", 37.85287, 127.06588),
            RouteStation(2, "235000210", "옥정중심상가", 37.82650, 127.08720),
            RouteStation(3, "235000315", "고읍지구입구", 37.80100, 127.07100),
            RouteStation(4, BOARD_STATION_ID, "덕현초교.덕고개", 37.79825, 127.08073),
            RouteStation(5, "235000510", "민락2지구입구", 37.74380, 127.09420),
            RouteStation(6, "123000611", "잠실광역환승센터", 37.51330, 127.10010),
            RouteStation(7, "235000511", "민락2지구입구(양주행)", 37.74410, 127.09460),
            RouteStation(8, "235000409", "덕현초교.덕고개(양주행)", 37.79835, 127.08090),
            RouteStation(9, "235000101", "양주덕정차고지", 37.85287, 127.06588),
        ),
    ),
    _R1306_ID: RouteStations(
        turn_seq=6,
        stations=(
            RouteStation(1, "235000102", "덕정역", 37.84320, 127.06120),
            RouteStation(2, "235000220", "회천2동행정복지센터", 37.82110, 127.06950),
            RouteStation(3, "235000315", "고읍지구입구", 37.80100, 127.07100),
            RouteStation(4, BOARD_STATION_ID, "덕현초교.덕고개", 37.79825, 127.08073),
            RouteStation(5, "235000520", "송산주공1단지", 37.73640, 127.09150),
            RouteStation(6, "123000002", "잠실역.잠실대교남단(중)", 37.51590, 127.09940),
            RouteStation(7, "235000409", "덕현초교.덕고개(양주행)", 37.79835, 127.08090),
            RouteStation(8, "235000102", "덕정역", 37.84320, 127.06120),
        ),
    ),
}


class DemoRoutePositionRepository:
    """데모 배포용 정적 정류장 좌표·샘플 차량 위치 저장소."""

    def load_route_stations(self, route_id: str) -> RouteStations | None:
        return _DEMO_STATIONS.get(route_id)

    def find_latest_positions(
        self, route_id: str, today: date, *, lookback_days: int, include_trial: bool
    ) -> LatestPositions | None:
        del lookback_days, include_trial
        collected_at = datetime.combine(today, time(7, 31, 10), tzinfo=KST)
        if route_id == _G1300_ID:
            return LatestPositions(
                collected_at=collected_at,
                records=(
                    PositionRecord(
                        collected_at=collected_at,
                        route_id=_G1300_ID,
                        veh_id="235000359",
                        plate_no="경기77바1234",
                        station_seq=3,
                        station_id="235000315",
                        state_cd=2,
                        remain_seat_cnt=3,
                        route_type_cd=None,
                        mode="run",
                        interval_sec=10,
                        is_holiday=False,
                    ),
                    PositionRecord(
                        collected_at=collected_at,
                        route_id=_G1300_ID,
                        veh_id="235000360",
                        plate_no="경기77바1298",
                        station_seq=2,
                        station_id="235000210",
                        state_cd=1,
                        remain_seat_cnt=18,
                        route_type_cd=None,
                        mode="run",
                        interval_sec=10,
                        is_holiday=False,
                    ),
                    PositionRecord(
                        collected_at=collected_at,
                        route_id=_G1300_ID,
                        veh_id="235000355",
                        plate_no="경기77바1201",
                        station_seq=5,
                        station_id="235000510",
                        state_cd=0,
                        remain_seat_cnt=0,
                        route_type_cd=None,
                        mode="run",
                        interval_sec=10,
                        is_holiday=False,
                    ),
                ),
            )
        if route_id == _R1306_ID:
            return LatestPositions(
                collected_at=collected_at,
                records=(
                    PositionRecord(
                        collected_at=collected_at,
                        route_id=_R1306_ID,
                        veh_id="235000412",
                        plate_no="경기77바5678",
                        station_seq=3,
                        station_id="235000315",
                        state_cd=1,
                        remain_seat_cnt=14,
                        route_type_cd=None,
                        mode="run",
                        interval_sec=30,
                        is_holiday=False,
                    ),
                    PositionRecord(
                        collected_at=collected_at,
                        route_id=_R1306_ID,
                        veh_id="235000401",
                        plate_no="경기77바5611",
                        station_seq=5,
                        station_id="235000520",
                        state_cd=0,
                        remain_seat_cnt=6,
                        route_type_cd=None,
                        mode="run",
                        interval_sec=30,
                        is_holiday=False,
                    ),
                ),
            )
        return None


class FallbackRoutePositionRepository:
    """실제 수집 파일 저장소를 먼저 조회하고, 기록이 없으면 데모 저장소로 폴백한다."""

    def __init__(self, primary: RoutePositionStore, fallback: RoutePositionStore) -> None:
        self._primary = primary
        self._fallback = fallback

    def load_route_stations(self, route_id: str) -> RouteStations | None:
        return self._primary.load_route_stations(route_id) or self._fallback.load_route_stations(
            route_id
        )

    def find_latest_positions(
        self, route_id: str, today: date, *, lookback_days: int, include_trial: bool
    ) -> LatestPositions | None:
        found = self._primary.find_latest_positions(
            route_id, today, lookback_days=lookback_days, include_trial=include_trial
        )
        if found is not None:
            return found
        return self._fallback.find_latest_positions(
            route_id, today, lookback_days=lookback_days, include_trial=include_trial
        )
