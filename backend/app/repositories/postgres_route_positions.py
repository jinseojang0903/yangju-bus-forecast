"""PostgreSQL 기반 노선 지도 저장소(RoutePositionStore).

Vercel 등 수집기 디스크(`data/collected/`)와 분리된 API 서버가 `FAKE_DATA=false` + `DATABASE_URL`
환경에서 `route_station`·`station`·`raw_poll`·`bus_position` 테이블만으로 노선 정류장 좌표와
최신 차량 위치를 조회한다. 이용자 요청 경로에서 GBIS 를 호출하지 않는다.
"""

import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from app.core.gbis_catalog import GBIS_BUS_LOCATION, KST
from app.labeling.records import PositionRecord
from app.loader.store import connect_kwargs
from app.repositories.route_positions import (
    LatestPositions,
    RouteStation,
    RouteStations,
    _require_route_id,
)


def _to_kst(moment: datetime) -> datetime:
    return moment.astimezone(KST)


class PostgresRoutePositionRepository:
    """PostgreSQL(`route_station`, `station`, `raw_poll`, `bus_position`) 기반 노선 지도 저장소."""

    def __init__(
        self,
        database_url: str,
        *,
        sslrootcert: Path | str | None = None,
        require_ssl: bool = True,
    ) -> None:
        self._database_url = database_url
        self._connect_kwargs = connect_kwargs(
            database_url,
            sslrootcert=str(sslrootcert) if sslrootcert is not None else None,
            require_ssl=require_ssl,
        )

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._database_url, **self._connect_kwargs)

    def load_route_stations(self, route_id: str) -> RouteStations | None:
        _require_route_id(route_id)
        sql = """
            SELECT rs.station_seq, rs.station_id, s.station_name, s.y, s.x, rs.is_turn_point
            FROM public.route_station rs
            JOIN public.station s ON s.station_id = rs.station_id
            WHERE rs.route_id = %s
              AND s.x IS NOT NULL
              AND s.y IS NOT NULL
            ORDER BY rs.station_seq
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (route_id,))
            rows = cur.fetchall()
        if not rows:
            return None

        stations: list[RouteStation] = []
        turn_seq: int | None = None
        for seq, station_id, name, lat_raw, lng_raw, is_turn in rows:
            lat = float(lat_raw)
            lng = float(lng_raw)
            if not (
                math.isfinite(lat)
                and math.isfinite(lng)
                and -90 <= lat <= 90
                and -180 <= lng <= 180
            ):
                continue
            seq_int = int(seq)
            if is_turn and turn_seq is None:
                turn_seq = seq_int
            stations.append(
                RouteStation(
                    station_seq=seq_int,
                    station_id=str(station_id),
                    name=str(name).strip() if name else "",
                    lat=lat,
                    lng=lng,
                )
            )
        if not stations or turn_seq is None:
            return None
        return RouteStations(turn_seq=turn_seq, stations=tuple(stations))

    def find_latest_positions(
        self,
        route_id: str,
        today: date,
        *,
        lookback_days: int,
        include_trial: bool,
    ) -> LatestPositions | None:
        """오늘부터 lookback_days 일 전까지 가장 최근 성공한 위치 호출 1건과 차량 목록을 읽는다.

        차량 0대(결과 없음, resultCode=4)도 유효한 최신 수집이므로 `raw_poll` 을 먼저 조회해
        가장 최근 성공 호출의 `raw_poll_id` 를 얻고, 그 호출의 `bus_position` 행을 가져온다.
        """
        _require_route_id(route_id)
        window_start = datetime.combine(
            today - timedelta(days=max(0, lookback_days)), datetime.min.time(), tzinfo=KST
        )
        window_end = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=KST)

        poll_sql = (
            """
            SELECT raw_poll_id, collected_at
            FROM public.raw_poll
            WHERE api = %s
              AND route_id = %s
              AND ok = true
              AND collected_at >= %s
              AND collected_at < %s
            ORDER BY collected_at DESC, raw_poll_id DESC
            LIMIT 1
            """
            if include_trial
            else """
            SELECT raw_poll_id, collected_at
            FROM public.raw_poll
            WHERE api = %s
              AND route_id = %s
              AND ok = true
              AND mode <> 'trial'
              AND collected_at >= %s
              AND collected_at < %s
            ORDER BY collected_at DESC, raw_poll_id DESC
            LIMIT 1
            """
        )
        pos_sql = """
            SELECT
                collected_at, route_id, veh_id, plate_no, station_seq,
                station_id, state_cd, remain_seat_cnt, mode, interval_sec, is_holiday
            FROM public.bus_position
            WHERE raw_poll_id = %s
              AND veh_id IS NOT NULL
              AND station_seq IS NOT NULL
            ORDER BY item_index
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(poll_sql, (GBIS_BUS_LOCATION.api, route_id, window_start, window_end))
            poll_row = cur.fetchone()
            if poll_row is None:
                return None
            raw_poll_id = int(poll_row[0])
            collected_at = _to_kst(poll_row[1])

            cur.execute(pos_sql, (raw_poll_id,))
            pos_rows = cur.fetchall()

        records = tuple(
            PositionRecord(
                collected_at=_to_kst(r[0]),
                route_id=str(r[1]),
                veh_id=str(r[2]),
                plate_no=r[3],
                station_seq=int(r[4]),
                station_id=r[5],
                state_cd=r[6],
                remain_seat_cnt=r[7],
                route_type_cd=None,
                mode=r[8] or "run",
                interval_sec=r[9],
                is_holiday=bool(r[10]),
            )
            for r in pos_rows
        )
        return LatestPositions(collected_at=collected_at, records=records)
