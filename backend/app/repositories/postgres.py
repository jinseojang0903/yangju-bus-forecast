"""PostgreSQL 예보 저장소(FAKE_DATA=false).

수집·적재된 테이블(`route`, `station`, `route_station`, `bus_arrival`, `bus_position`,
`trip`, `trip_label`, `case_feature`, `segment_time`, `publish_decision`)을 읽어
`app/forecast/` 순수 계산 함수로 실시간 예보 스냅샷을 계산하고,
`forecast_group`·`forecast_snapshot` 에 영속화한다.

보안:
- 모든 SQL 은 고정 문자열 + 파라미터 바인딩만 사용한다.
- SSL 검증은 `app.loader.store.connect_kwargs` 와 같은 규칙을 적용한다.
- 접속 문자열·비밀번호는 로그나 예외에 출력하지 않는다.
"""

import json
import math
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg

from app.core.api_policy import SERVICE_OUTSIDE_MESSAGE
from app.core.gbis_catalog import BOARD_STATION_ID, COLLECT_TARGET, KST
from app.core.rules import (
    ARRIVAL_RULES,
    CASE_FEATURE_RULE_VERSION,
    FORECAST_RULES,
    LABEL_RULE_VERSION,
    RULES_VERSION,
)
from app.forecast.alternatives import decide_alternatives, meets_deadline, resolve_deadline
from app.forecast.engine import forecast_bus
from app.forecast.interfaces import (
    BusState,
    CaseFeature,
    DecisionStatus,
    LabeledCase,
    SegmentTimeRecord,
)
from app.forecast.interfaces import (
    Forecast as DomainForecast,
)
from app.forecast.risk import risk_level
from app.forecast.segment import segment_p90, time_bin_for
from app.forecast.service_time import in_forecast_hours, is_stale, next_refresh_at, service_state
from app.labeling.records import PositionRecord
from app.labeling.targets import TargetStop
from app.labeling.trips import Trip, build_trips
from app.loader.store import connect_kwargs
from app.schemas.common import ArrivalEstimateSource, BusSource, LeadTimeMin
from app.schemas.snapshot import (
    AlternativeCandidate,
    Alternatives,
    Bus,
    Forecast,
    ForecastInputs,
    Recommended,
    ServiceInfo,
    SnapshotDestination,
    SnapshotResponse,
    SnapshotStation,
)
from app.schemas.stations import (
    DestinationItem,
    RouteItem,
    StationItem,
    StationRoutesResponse,
)

DEFAULT_DESTINATION_ID = "jamsil"


def _to_kst(moment: datetime) -> datetime:
    return moment.astimezone(KST)


def _minutes_to_arrival(arrival_at: datetime | None, now: datetime) -> int | None:
    if arrival_at is None:
        return None
    remaining_sec = (arrival_at - now).total_seconds()
    return max(0, math.ceil(remaining_sec / 60))


def _arrival_source_for_rank(rank: int) -> BusSource:
    return "arrival_1st" if rank == 1 else "arrival_2nd"


def _to_api_forecast(item: DomainForecast) -> Forecast:
    prob = item.no_seat_probability
    level = risk_level(prob) if (item.status == "ok" and prob is not None) else None
    return Forecast(
        lead_time_min=item.lead_time_min,  # type: ignore[arg-type]
        status=item.status,
        issued_at=item.issued_at,
        no_seat_probability=prob,
        n=item.n,
        k=item.k,
        risk_level=level,
        preliminary=item.preliminary,
        inputs=ForecastInputs(seats=item.input_seats, headway_min=item.input_headway_min),
    )


class PostgresForecastRepository:
    """PostgreSQL 기반 운영 `ForecastRepository` 구현."""

    def __init__(
        self,
        database_url: str,
        *,
        sslrootcert: Path | str | None = None,
        require_ssl: bool = True,
        clock: Callable[[], datetime] = lambda: datetime.now(KST),
    ) -> None:
        self._database_url = database_url
        self._connect_kwargs = connect_kwargs(
            database_url,
            sslrootcert=sslrootcert,
            require_ssl=require_ssl,
        )
        # 트랜잭션 제어를 위해 autocommit=False 로 접속한다.
        self._connect_kwargs["autocommit"] = False
        self._clock = clock

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._database_url, **self._connect_kwargs)

    def close(self) -> None:
        """lifespan 종료 훅 호환용(요청별 연결을 닫으므로 추가 정리 없음)."""

    # -----------------------------------------------------------------------
    # F01: 정류장·노선 기준정보
    # -----------------------------------------------------------------------
    def list_stations(self) -> list[StationItem]:
        sql = """
            SELECT station_id, station_name, mobile_no
            FROM public.station
            WHERE station_id = %s
            ORDER BY station_id
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (BOARD_STATION_ID,))
            rows = cur.fetchall()
        return [
            StationItem(
                station_id=row[0],
                name=row[1],
                direction_label=COLLECT_TARGET.direction_label,
                mobile_no=row[2],
            )
            for row in rows
        ]

    def get_station_routes(self, station_id: str) -> StationRoutesResponse | None:
        station_sql = """
            SELECT station_id, station_name
            FROM public.station
            WHERE station_id = %s
        """
        routes_sql = """
            SELECT
                r.route_id,
                r.route_name,
                alight_st.station_id,
                alight_st.station_name
            FROM public.route r
            JOIN public.route_station board_rs
              ON board_rs.route_id = r.route_id
             AND board_rs.station_id = %s
            JOIN public.route_station turn_rs
              ON turn_rs.route_id = r.route_id
             AND turn_rs.is_turn_point = true
            JOIN public.station alight_st
              ON alight_st.station_id = turn_rs.station_id
            WHERE r.is_label_target = true
              AND board_rs.station_seq < turn_rs.station_seq
            ORDER BY r.route_name
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(station_sql, (station_id,))
            if cur.fetchone() is None:
                return None
            cur.execute(routes_sql, (station_id,))
            route_rows = cur.fetchall()

        if not route_rows:
            return None

        routes = [
            RouteItem(
                route_id=row[0],
                route_name=row[1],
                alight_station_id=row[2],
                alight_station_name=row[3],
            )
            for row in route_rows
        ]
        return StationRoutesResponse(
            station_id=station_id,
            destinations=[
                DestinationItem(
                    destination_id=DEFAULT_DESTINATION_ID,
                    name=COLLECT_TARGET.destination_name,
                    routes=routes,
                )
            ],
        )

    # -----------------------------------------------------------------------
    # F02~F04·F07: 실시간 스냅샷 계산 및 영속화
    # -----------------------------------------------------------------------
    def get_snapshot(
        self,
        station_id: str,
        destination_id: str,
        deadline: str | None,
    ) -> SnapshotResponse | None:
        if destination_id != DEFAULT_DESTINATION_ID:
            return None

        now = _to_kst(self._clock())
        with self._connect() as conn:
            station_row = self._fetch_station(conn, station_id)
            if station_row is None:
                return None
            station_name = station_row[1]

            target_stops = self._fetch_target_stops(conn, station_id)
            if not target_stops:
                return None

            state, next_start = service_state(now)
            in_collection = state != "outside_collection"
            route_ids = list(target_stops.keys())

            data_updated_at = self._fetch_latest_data_updated_at(conn, station_id, route_ids)
            deadline_at = resolve_deadline(deadline, now) if deadline else None

            buses: list[Bus] = []
            domain_forecasts_by_bus: list[tuple[Bus, list[DomainForecast]]] = []
            candidates: list[AlternativeCandidate] = []

            if in_collection:
                arrivals = self._fetch_latest_arrivals(conn, station_id, route_ids, now.date())
                day_trips_by_route = self._fetch_day_trips(conn, route_ids, now.date())
                history_by_route = self._fetch_labeled_cases(conn, station_id, route_ids, now)
                decisions_by_route = self._fetch_publish_decisions(conn, station_id, route_ids)
                segments_by_route = self._fetch_segment_times(conn, route_ids)

                for arrival in arrivals:
                    route_id = arrival["route_id"]
                    stop = target_stops[route_id]
                    source = _arrival_source_for_rank(arrival["arrival_rank"])
                    collected_at: datetime = _to_kst(arrival["collected_at"])
                    station_arrival_at, est_source = self._resolve_arrival_time(
                        collected_at,
                        arrival["predict_time_sec"],
                        arrival["predict_time_min"],
                    )
                    seats = arrival["remain_seat_cnt"]
                    current_seats = seats if (seats is not None and seats >= 0) else None
                    veh_id: str | None = arrival["veh_id"]
                    route_trips = day_trips_by_route.get(route_id, [])
                    matched_trip = self._match_vehicle_trip(route_trips, veh_id)

                    bus_state = BusState(
                        route_id=route_id,
                        veh_id=veh_id,
                        station_id=station_id,
                        source=source,
                        station_arrival_at=station_arrival_at,
                        arrival_estimate_source=est_source,
                        current_seats=current_seats,
                        seats_updated_at=collected_at,
                        trip=matched_trip,
                    )
                    domain_forecasts = forecast_bus(
                        bus_state,
                        now=now,
                        rules=FORECAST_RULES,
                        history=history_by_route.get(route_id, ()),
                        publish_decisions=decisions_by_route.get(route_id, {}),
                        day_trips=route_trips,
                        target_station=stop,
                    )
                    api_forecasts = [_to_api_forecast(f) for f in domain_forecasts]
                    selected_domain = next((f for f in domain_forecasts if f.is_selected), None)
                    selected_lead: LeadTimeMin | None = (
                        selected_domain.lead_time_min  # type: ignore[assignment]
                        if selected_domain is not None
                        else None
                    )
                    bus_model = Bus(
                        route_id=route_id,
                        route_name=stop.route_name,
                        vehicle_id=veh_id,
                        plate_no=arrival["plate_no"],
                        source=source,
                        station_arrival_at=station_arrival_at,
                        arrival_estimate_source=est_source,
                        minutes_to_arrival=_minutes_to_arrival(station_arrival_at, now),
                        in_forecast_hours=(
                            in_forecast_hours(station_arrival_at)
                            if station_arrival_at is not None
                            else False
                        ),
                        current_seats=current_seats,
                        seats_updated_at=collected_at,
                        selected_lead_time_min=selected_lead,
                        forecasts=api_forecasts,
                    )
                    buses.append(bus_model)
                    domain_forecasts_by_bus.append((bus_model, domain_forecasts))

                    dest_arrival = self._estimate_destination_arrival(
                        route_id, station_arrival_at, segments_by_route.get(route_id, ())
                    )
                    selected_api = (
                        next((f for f in api_forecasts if f.lead_time_min == selected_lead), None)
                        if selected_lead is not None
                        else None
                    )
                    candidates.append(
                        AlternativeCandidate(
                            route_id=route_id,
                            route_name=stop.route_name,
                            vehicle_id=veh_id,
                            source=source,
                            station_arrival_at=station_arrival_at,
                            destination_arrival_at=dest_arrival,
                            meets_deadline=meets_deadline(dest_arrival, deadline_at),
                            lead_time_min=selected_lead,
                            no_seat_probability=(
                                selected_api.no_seat_probability if selected_api else None
                            ),
                            risk_level=selected_api.risk_level if selected_api else None,
                        )
                    )

            alt_status, recommendation, switch = decide_alternatives(candidates, deadline_at)
            recommended = (
                Recommended(
                    route_id=recommendation.route_id,
                    vehicle_id=recommendation.vehicle_id,
                    reason_code=recommendation.reason_code,
                )
                if recommendation is not None
                else None
            )

            snapshot_id = uuid4()
            snapshot = SnapshotResponse(
                snapshot_id=snapshot_id,
                computed_at=now,
                next_refresh_at=next_refresh_at(now, data_updated_at),
                rules_version=RULES_VERSION,
                data_updated_at=data_updated_at,
                stale=in_collection and is_stale(now, data_updated_at),
                service=ServiceInfo(
                    state=state,
                    message=None if state == "in_service" else SERVICE_OUTSIDE_MESSAGE,
                    next_forecast_start_at=next_start,
                ),
                station=SnapshotStation(
                    station_id=station_id,
                    name=station_name,
                    direction_label=COLLECT_TARGET.direction_label,
                ),
                destination=SnapshotDestination(
                    destination_id=destination_id,
                    name=COLLECT_TARGET.destination_name,
                ),
                deadline=deadline,
                walk_minutes_allowed=COLLECT_TARGET.walk_minutes_allowed,
                buses=buses,
                alternatives=Alternatives(
                    status=alt_status,
                    recommended=recommended,
                    switch_suggested=switch,
                    candidates=candidates,
                ),
            )
            self._persist_snapshot(
                conn,
                snapshot,
                deadline_at=deadline_at,
                recommended_source=recommendation.source if recommendation else None,
                domain_forecasts_by_bus=domain_forecasts_by_bus,
            )
            return snapshot

    def find_snapshot(self, snapshot_id: UUID) -> SnapshotResponse | None:
        group_sql = """
            SELECT
                fg.forecast_group_id,
                fg.computed_at,
                fg.next_refresh_at,
                fg.rules_version,
                fg.station_id,
                st.station_name,
                fg.destination_id,
                fg.deadline_at,
                fg.service_state,
                fg.next_forecast_start_at,
                fg.stale,
                fg.data_updated_at,
                fg.alternative_status,
                fg.recommended_route_id,
                fg.recommended_veh_id,
                fg.recommended_reason_code,
                fg.switch_suggested,
                fg.candidates
            FROM public.forecast_group fg
            JOIN public.station st ON st.station_id = fg.station_id
            WHERE fg.forecast_group_id = %s
        """
        rows_sql = """
            SELECT
                fs.route_id,
                r.route_name,
                fs.veh_id,
                fs.plate_no,
                fs.source,
                fs.station_arrival_at,
                fs.arrival_estimate_source,
                fs.in_forecast_hours,
                fs.current_seats,
                fs.seats_updated_at,
                fs.lead_time_min,
                fs.status,
                fs.issued_at,
                fs.no_seat_probability,
                fs.n,
                fs.k,
                fs.preliminary,
                fs.input_seats,
                fs.input_headway_min,
                fs.is_selected
            FROM public.forecast_snapshot fs
            JOIN public.route r ON r.route_id = fs.route_id
            WHERE fs.forecast_group_id = %s
            ORDER BY fs.forecast_snapshot_id
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(group_sql, (snapshot_id,))
            group = cur.fetchone()
            if group is None:
                return None
            cur.execute(rows_sql, (snapshot_id,))
            snap_rows = cur.fetchall()

        computed_at = _to_kst(group[1])
        next_refresh = _to_kst(group[2])
        deadline_at = _to_kst(group[7]) if group[7] is not None else None
        next_forecast_start = _to_kst(group[9]) if group[9] is not None else None
        data_updated_at = _to_kst(group[11]) if group[11] is not None else None

        grouped_buses: dict[tuple[str, str], dict[str, Any]] = {}
        for row in snap_rows:
            bus_key = (row[0], row[4])
            entry = grouped_buses.get(bus_key)
            arrival_at = _to_kst(row[5]) if row[5] is not None else None
            seats_at = _to_kst(row[9]) if row[9] is not None else None
            if entry is None:
                entry = {
                    "route_id": row[0],
                    "route_name": row[1],
                    "vehicle_id": row[2],
                    "plate_no": row[3],
                    "source": row[4],
                    "station_arrival_at": arrival_at,
                    "arrival_estimate_source": row[6],
                    "in_forecast_hours": row[7],
                    "current_seats": row[8],
                    "seats_updated_at": seats_at,
                    "selected_lead_time_min": None,
                    "forecasts": [],
                }
                grouped_buses[bus_key] = entry
            prob = float(row[13]) if row[13] is not None else None
            level = risk_level(prob) if (row[11] == "ok" and prob is not None) else None
            if row[19]:
                entry["selected_lead_time_min"] = int(row[10])
            entry["forecasts"].append(
                Forecast(
                    lead_time_min=int(row[10]),  # type: ignore[arg-type]
                    status=row[11],
                    issued_at=_to_kst(row[12]) if row[12] is not None else None,
                    no_seat_probability=prob,
                    n=row[14],
                    k=row[15],
                    risk_level=level,
                    preliminary=bool(row[16]),
                    inputs=ForecastInputs(
                        seats=row[17],
                        headway_min=float(row[18]) if row[18] is not None else None,
                    ),
                )
            )

        buses = [
            Bus(
                route_id=item["route_id"],
                route_name=item["route_name"],
                vehicle_id=item["vehicle_id"],
                plate_no=item["plate_no"],
                source=item["source"],
                station_arrival_at=item["station_arrival_at"],
                arrival_estimate_source=item["arrival_estimate_source"],
                minutes_to_arrival=_minutes_to_arrival(item["station_arrival_at"], computed_at),
                in_forecast_hours=item["in_forecast_hours"],
                current_seats=item["current_seats"],
                seats_updated_at=item["seats_updated_at"],
                selected_lead_time_min=item["selected_lead_time_min"],
                forecasts=sorted(item["forecasts"], key=lambda f: f.lead_time_min, reverse=True),
            )
            for item in grouped_buses.values()
        ]

        raw_candidates = group[17] if isinstance(group[17], list) else []
        candidates = [AlternativeCandidate.model_validate(c) for c in raw_candidates]
        recommended = (
            Recommended(route_id=group[13], vehicle_id=group[14], reason_code=group[15])
            if group[12] == "recommended" and group[13] and group[15]
            else None
        )
        svc_state = group[8]
        return SnapshotResponse(
            snapshot_id=group[0],
            computed_at=computed_at,
            next_refresh_at=next_refresh,
            rules_version=group[3],
            data_updated_at=data_updated_at,
            stale=bool(group[10]),
            service=ServiceInfo(
                state=svc_state,
                message=None if svc_state == "in_service" else SERVICE_OUTSIDE_MESSAGE,
                next_forecast_start_at=next_forecast_start,
            ),
            station=SnapshotStation(
                station_id=group[4],
                name=group[5],
                direction_label=COLLECT_TARGET.direction_label,
            ),
            destination=SnapshotDestination(
                destination_id=group[6],
                name=COLLECT_TARGET.destination_name,
            ),
            deadline=deadline_at.strftime("%H:%M") if deadline_at is not None else None,
            walk_minutes_allowed=COLLECT_TARGET.walk_minutes_allowed,
            buses=buses,
            alternatives=Alternatives(
                status=group[12],
                recommended=recommended,
                switch_suggested=bool(group[16]),
                candidates=candidates,
            ),
        )

    # -----------------------------------------------------------------------
    # F08: LLM 호출 로그 저장 및 일일 호출 수 집계
    # -----------------------------------------------------------------------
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
    ) -> None:
        # llm_log.fallback_reason CHECK 는 check_failed·timeout·error·daily_limit 만 허용한다.
        db_reason = fallback_reason if fallback_reason != "llm_disabled" else None
        if is_fallback and db_reason is None:
            return
        sql = """
            INSERT INTO public.llm_log (
                kind, forecast_group_id, model, latency_ms, checks,
                is_fallback, fallback_reason, error_code, query_hmac
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)
        """
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    kind,
                    forecast_group_id,
                    model,
                    latency_ms,
                    json.dumps(dict(checks)) if checks is not None else None,
                    is_fallback,
                    db_reason,
                    error_code,
                    query_hmac,
                ),
            )

    def count_llm_calls_today(self, now: datetime) -> int:
        day_start = datetime.combine(_to_kst(now).date(), datetime.min.time(), tzinfo=KST)
        sql = "SELECT count(*) FROM public.llm_log WHERE created_at >= %s"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (day_start,))
            row = cur.fetchone()
        return int(row[0]) if row is not None else 0

    # -----------------------------------------------------------------------
    # 내부 조회·조립·저장 도우미
    # -----------------------------------------------------------------------
    @staticmethod
    def _fetch_station(conn: psycopg.Connection[Any], station_id: str) -> tuple[str, str] | None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT station_id, station_name FROM public.station WHERE station_id = %s",
                (station_id,),
            )
            return cur.fetchone()

    @staticmethod
    def _fetch_target_stops(
        conn: psycopg.Connection[Any], station_id: str
    ) -> dict[str, TargetStop]:
        sql = """
            SELECT r.route_id, r.route_name, rs.station_seq
            FROM public.route r
            JOIN public.route_station rs ON rs.route_id = r.route_id
            WHERE r.is_label_target = true AND rs.station_id = %s
            ORDER BY r.route_name
        """
        with conn.cursor() as cur:
            cur.execute(sql, (station_id,))
            rows = cur.fetchall()
        return {
            row[0]: TargetStop(
                route_id=row[0], route_name=row[1], station_id=station_id, station_seq=int(row[2])
            )
            for row in rows
        }

    @staticmethod
    def _fetch_latest_data_updated_at(
        conn: psycopg.Connection[Any], station_id: str, route_ids: list[str]
    ) -> datetime | None:
        sql = """
            SELECT GREATEST(
                (SELECT max(collected_at) FROM public.bus_arrival
                  WHERE station_id = %s AND route_id = ANY(%s)),
                (SELECT max(collected_at) FROM public.bus_position
                  WHERE route_id = ANY(%s))
            )
        """
        with conn.cursor() as cur:
            cur.execute(sql, (station_id, route_ids, route_ids))
            row = cur.fetchone()
        return _to_kst(row[0]) if (row is not None and row[0] is not None) else None

    @staticmethod
    def _fetch_latest_arrivals(
        conn: psycopg.Connection[Any], station_id: str, route_ids: list[str], service_day: date
    ) -> list[dict[str, Any]]:
        day_start = datetime.combine(service_day, datetime.min.time(), tzinfo=KST)
        sql = """
            WITH latest_poll AS (
                SELECT route_id, max(collected_at) AS max_at
                FROM public.bus_arrival
                WHERE station_id = %s AND route_id = ANY(%s) AND collected_at >= %s
                GROUP BY route_id
            )
            SELECT
                ba.route_id,
                ba.arrival_rank,
                ba.collected_at,
                ba.veh_id,
                ba.plate_no,
                ba.predict_time_sec,
                ba.predict_time_min,
                ba.remain_seat_cnt
            FROM public.bus_arrival ba
            JOIN latest_poll lp
              ON lp.route_id = ba.route_id AND lp.max_at = ba.collected_at
            WHERE ba.station_id = %s
            ORDER BY COALESCE(ba.predict_time_sec, ba.predict_time_min * 60, 999999),
                     ba.route_id, ba.arrival_rank
        """
        with conn.cursor() as cur:
            cur.execute(sql, (station_id, route_ids, day_start, station_id))
            rows = cur.fetchall()
        return [
            {
                "route_id": r[0],
                "arrival_rank": int(r[1]),
                "collected_at": r[2],
                "veh_id": r[3],
                "plate_no": r[4],
                "predict_time_sec": r[5],
                "predict_time_min": r[6],
                "remain_seat_cnt": r[7],
            }
            for r in rows
        ]

    @staticmethod
    def _fetch_day_trips(
        conn: psycopg.Connection[Any], route_ids: list[str], service_day: date
    ) -> dict[str, list[Trip]]:
        day_start = datetime.combine(service_day, datetime.min.time(), tzinfo=KST)
        day_end = day_start + timedelta(days=1)
        sql = """
            SELECT
                collected_at, route_id, veh_id, plate_no, station_seq,
                station_id, state_cd, remain_seat_cnt, mode, interval_sec, is_holiday
            FROM public.bus_position
            WHERE route_id = ANY(%s)
              AND collected_at >= %s
              AND collected_at < %s
              AND veh_id IS NOT NULL
              AND station_seq IS NOT NULL
            ORDER BY collected_at
        """
        with conn.cursor() as cur:
            cur.execute(sql, (route_ids, day_start, day_end))
            rows = cur.fetchall()
        positions = [
            PositionRecord(
                collected_at=_to_kst(r[0]),
                route_id=r[1],
                veh_id=r[2],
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
            for r in rows
        ]
        by_route: dict[str, list[Trip]] = defaultdict(list)
        for trip in build_trips(positions):
            by_route[trip.route_id].append(trip)
        return by_route

    @staticmethod
    def _fetch_labeled_cases(
        conn: psycopg.Connection[Any], station_id: str, route_ids: list[str], now: datetime
    ) -> dict[str, list[LabeledCase]]:
        sql = """
            SELECT
                cf.trip_key,
                cf.service_date,
                cf.route_id,
                cf.station_id,
                cf.lead_time_min,
                cf.reference_at,
                cf.reference_basis,
                cf.seats,
                cf.headway_min,
                cf.rule_version,
                tl.label,
                tl.grade,
                tl.rule_version,
                tl.confirmed_at
            FROM public.case_feature cf
            JOIN public.trip t ON t.trip_key = cf.trip_key
            JOIN public.trip_label tl
              ON tl.trip_id = t.trip_id
             AND tl.station_id = cf.station_id
             AND tl.rule_version = %s
            LEFT JOIN public.service_day sd ON sd.service_date = cf.service_date
            WHERE cf.station_id = %s
              AND cf.route_id = ANY(%s)
              AND cf.rule_version = %s
              AND cf.computable = true
              AND t.is_trial = false
              AND t.is_holiday = false
              AND COALESCE(sd.is_holiday, false) = false
              AND COALESCE(sd.operation_kind, 'regular') = 'regular'
              AND tl.grade IN ('strict', 'relaxed')
              AND tl.confirmed_at < %s
        """
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (LABEL_RULE_VERSION, station_id, route_ids, CASE_FEATURE_RULE_VERSION, now),
            )
            rows = cur.fetchall()
        by_route: dict[str, list[LabeledCase]] = defaultdict(list)
        for r in rows:
            feature = CaseFeature(
                trip_key=r[0],
                service_date=r[1],
                route_id=r[2],
                station_id=r[3],
                lead_time_min=int(r[4]),
                reference_at=_to_kst(r[5]) if r[5] is not None else None,
                reference_basis=r[6],
                seats=int(r[7]) if r[7] is not None else None,
                headway_min=float(r[8]) if r[8] is not None else None,
                computable=True,
                uncomputable_reason=None,
                rule_version=r[9],
            )
            by_route[r[2]].append(
                LabeledCase(
                    feature=feature,
                    label=int(r[10]) if r[10] is not None else None,
                    label_grade=r[11],
                    label_rule_version=r[12],
                    confirmed_at=_to_kst(r[13]) if r[13] is not None else None,
                )
            )
        return by_route

    @staticmethod
    def _fetch_publish_decisions(
        conn: psycopg.Connection[Any], station_id: str, route_ids: list[str]
    ) -> dict[str, dict[int, DecisionStatus]]:
        sql = """
            SELECT DISTINCT ON (route_id, lead_time_min)
                route_id, lead_time_min, decision_status
            FROM public.publish_decision
            WHERE station_id = %s
              AND route_id = ANY(%s)
              AND rules_version = %s
            ORDER BY route_id, lead_time_min, decided_at DESC, publish_decision_id DESC
        """
        with conn.cursor() as cur:
            cur.execute(sql, (station_id, route_ids, RULES_VERSION))
            rows = cur.fetchall()
        decisions: dict[str, dict[int, DecisionStatus]] = defaultdict(dict)
        for route_id, lead_time_min, status in rows:
            decisions[route_id][int(lead_time_min)] = status
        return decisions

    @staticmethod
    def _fetch_segment_times(
        conn: psycopg.Connection[Any], route_ids: list[str]
    ) -> dict[str, list[SegmentTimeRecord]]:
        sql = """
            SELECT
                route_id, service_date, time_bin, from_seq, to_seq,
                duration_sec, is_trial, is_holiday
            FROM public.segment_time
            WHERE route_id = ANY(%s)
              AND is_trial = false
              AND is_holiday = false
        """
        with conn.cursor() as cur:
            cur.execute(sql, (route_ids,))
            rows = cur.fetchall()
        by_route: dict[str, list[SegmentTimeRecord]] = defaultdict(list)
        for r in rows:
            by_route[r[0]].append(
                SegmentTimeRecord(
                    route_id=r[0],
                    service_date=r[1],
                    time_bin=r[2],
                    from_seq=int(r[3]),
                    to_seq=int(r[4]),
                    duration_sec=int(r[5]),
                    is_trial=bool(r[6]),
                    is_holiday=bool(r[7]),
                )
            )
        return by_route

    @staticmethod
    def _resolve_arrival_time(
        collected_at: datetime,
        predict_time_sec: int | None,
        predict_time_min: int | None,
    ) -> tuple[datetime | None, ArrivalEstimateSource | None]:
        if predict_time_sec is not None and predict_time_sec >= 0:
            return collected_at + timedelta(seconds=predict_time_sec), "predict_time_sec"
        if predict_time_min is not None and predict_time_min >= 0:
            return collected_at + timedelta(minutes=predict_time_min), "predict_time_min"
        return None, None

    @staticmethod
    def _match_vehicle_trip(trips: list[Trip], veh_id: str | None) -> Trip | None:
        if veh_id is None:
            return None
        matches = [t for t in trips if t.veh_id == veh_id]
        return max(matches, key=lambda t: t.end_at, default=None)

    @staticmethod
    def _estimate_destination_arrival(
        route_id: str,
        station_arrival_at: datetime | None,
        segments: tuple[SegmentTimeRecord, ...] | list[SegmentTimeRecord],
    ) -> datetime | None:
        if station_arrival_at is None:
            return None
        p90_sec = segment_p90(route_id, time_bin_for(station_arrival_at), segments, ARRIVAL_RULES)
        if p90_sec is None:
            return None
        return station_arrival_at + timedelta(seconds=p90_sec)

    @staticmethod
    def _persist_snapshot(
        conn: psycopg.Connection[Any],
        snapshot: SnapshotResponse,
        *,
        deadline_at: datetime | None,
        recommended_source: BusSource | None,
        domain_forecasts_by_bus: list[tuple[Bus, list[DomainForecast]]],
    ) -> None:
        group_sql = """
            INSERT INTO public.forecast_group (
                forecast_group_id, computed_at, next_refresh_at, rules_version,
                label_rule_version, station_id, destination_id, deadline_at,
                service_state, next_forecast_start_at, stale, data_updated_at,
                alternative_status, recommended_route_id, recommended_veh_id,
                recommended_source, recommended_reason_code, switch_suggested, candidates
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
            )
        """
        snap_sql = """
            INSERT INTO public.forecast_snapshot (
                forecast_group_id, route_id, veh_id, plate_no, source,
                station_arrival_at, arrival_estimate_source, in_forecast_hours,
                current_seats, seats_updated_at, lead_time_min, status, issued_at,
                no_seat_probability, n, k, preliminary, input_seats, input_headway_min,
                is_selected, case_trip_keys
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
        """
        candidates_json = json.dumps(
            [c.model_dump(mode="json", by_alias=True) for c in snapshot.alternatives.candidates],
            ensure_ascii=False,
        )
        rec = snapshot.alternatives.recommended
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                group_sql,
                (
                    snapshot.snapshot_id,
                    snapshot.computed_at,
                    snapshot.next_refresh_at,
                    snapshot.rules_version,
                    LABEL_RULE_VERSION,
                    snapshot.station.station_id,
                    snapshot.destination.destination_id,
                    deadline_at,
                    snapshot.service.state,
                    snapshot.service.next_forecast_start_at,
                    snapshot.stale,
                    snapshot.data_updated_at,
                    snapshot.alternatives.status,
                    rec.route_id if rec else None,
                    rec.vehicle_id if rec else None,
                    recommended_source if rec else None,
                    rec.reason_code if rec else None,
                    snapshot.alternatives.switch_suggested,
                    candidates_json,
                ),
            )
            for bus, domain_forecasts in domain_forecasts_by_bus:
                for df in domain_forecasts:
                    cur.execute(
                        snap_sql,
                        (
                            snapshot.snapshot_id,
                            bus.route_id,
                            bus.vehicle_id,
                            bus.plate_no,
                            bus.source,
                            bus.station_arrival_at,
                            bus.arrival_estimate_source,
                            bus.in_forecast_hours,
                            bus.current_seats,
                            bus.seats_updated_at,
                            df.lead_time_min,
                            df.status,
                            df.issued_at,
                            df.no_seat_probability,
                            df.n,
                            df.k,
                            df.preliminary,
                            df.input_seats,
                            round(df.input_headway_min, 2)
                            if df.input_headway_min is not None
                            else None,
                            df.is_selected,
                            list(df.case_trip_keys) if df.n is not None else None,
                        ),
                    )
