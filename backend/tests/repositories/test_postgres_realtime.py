"""DB 기반 노선 지도·수집 상태 저장소 단위 테스트 및 PostgreSQL 17 통합 테스트."""

import os
from datetime import date, datetime, time, timedelta

import psycopg
import pytest

from app.api.deps import get_collector_status_repository, get_route_position_repository
from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_1306, ROUTE_G1300
from app.core.settings import Settings
from app.loader.store import connect_kwargs
from app.repositories.collector_status import CollectorStatusRead
from app.repositories.demo_route_positions import FallbackRoutePositionRepository
from app.repositories.postgres_collector_status import (
    PostgresCollectorStatusRepository,
    db_monitored_targets,
)
from app.repositories.postgres_route_positions import PostgresRoutePositionRepository
from app.services.health import HealthService, evaluate_status

INTEGRATION_URL_ENV = "LOADER_TEST_DATABASE_URL"
MARKER_TABLE = "public._loader_test_marker"
G1300 = str(ROUTE_G1300.route_id)
R1306 = str(ROUTE_1306.route_id)
ALIGHT_G1300 = "123000611"
RT_DAY = date(2099, 3, 4)  # 수요일(평일)


def test_db_monitored_targets_and_evaluate_status_in_window() -> None:
    monitored = db_monitored_targets()
    assert set(monitored.keys()) == {"location:G1300", "location:1306", "arrival:덕현초교"}

    now = datetime(2026, 10, 8, 7, 30, 0, tzinfo=KST)
    fresh = (now - timedelta(seconds=5)).isoformat()
    read = CollectorStatusRead(
        state="ok",
        data={
            "date": "2026-10-08",
            "last_success_at": fresh,
            "targets": {
                "location:G1300": {
                    "interval_sec": 10,
                    "consecutive_failures": 0,
                    "last_success_at": fresh,
                },
                "location:1306": {
                    "interval_sec": 30,
                    "consecutive_failures": 0,
                    "last_success_at": fresh,
                },
                "arrival:덕현초교": {
                    "interval_sec": 30,
                    "consecutive_failures": 0,
                    "last_success_at": fresh,
                },
            },
        },
        monitored_targets=monitored,
    )
    # 나머지 10개 노선이 DB 에 없어도 DB 감시 대상 3개가 정상이면 ok 를 반환한다.
    assert evaluate_status(read, now) == "ok"


def test_deps_select_postgres_repos_when_live_db_mode() -> None:
    live_settings = Settings(
        _env_file=None,
        fake_data=False,
        demo_route_map=False,
        database_url="postgresql://user:pass@localhost:5432/yangju",
    )
    assert isinstance(
        get_collector_status_repository(live_settings), PostgresCollectorStatusRepository
    )
    assert isinstance(get_route_position_repository(live_settings), PostgresRoutePositionRepository)

    fallback_settings = Settings(
        _env_file=None,
        fake_data=False,
        demo_route_map=True,
        database_url="postgresql://user:pass@localhost:5432/yangju",
    )
    assert isinstance(
        get_route_position_repository(fallback_settings), FallbackRoutePositionRepository
    )


def _cleanup_rt_test(url: str, require_ssl: bool) -> None:
    kwargs = connect_kwargs(url, require_ssl=require_ssl)
    kwargs["autocommit"] = False
    with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "DELETE FROM public.bus_position WHERE raw_poll_id IN "
            "(SELECT raw_poll_id FROM public.raw_poll WHERE jsonl_file LIKE '2099-03-%')"
        )
        cur.execute("DELETE FROM public.raw_poll WHERE jsonl_file LIKE '2099-03-%'")


def test_postgres_route_positions_and_health_integration() -> None:
    url = os.environ.get(INTEGRATION_URL_ENV, "").strip()
    if not url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 없어 Postgres 실시간 저장소 통합 시험을 건너뛴다")
    configured = Settings().database_url.get_secret_value().strip()
    if configured and configured == url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 운영 DATABASE_URL 과 같아 건너뛴다")
    require_ssl = os.environ.get("LOADER_TEST_REQUIRE_SSL", "1") != "0"
    with psycopg.connect(url, **connect_kwargs(url, require_ssl=require_ssl)) as conn:
        marker = conn.execute("SELECT to_regclass(%s) IS NOT NULL", (MARKER_TABLE,)).fetchone()
    if marker is None or marker[0] is not True:
        pytest.skip(f"시험 DB 표시 테이블 {MARKER_TABLE} 이 없어 건너뛴다")

    _cleanup_rt_test(url, require_ssl)
    try:
        now = datetime.combine(RT_DAY, time(7, 30, 0), tzinfo=KST)
        t_ok = now - timedelta(seconds=5)
        kwargs = connect_kwargs(url, require_ssl=require_ssl)
        kwargs["autocommit"] = False
        with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.route (route_id, route_name, is_collected, is_label_target)
                VALUES (%s, 'G1300', true, true), (%s, '1306', true, true)
                ON CONFLICT (route_id) DO UPDATE SET is_label_target = true
                """,
                (G1300, R1306),
            )
            cur.execute(
                """
                INSERT INTO public.station (station_id, station_name, x, y)
                VALUES (%s, '덕현초교.덕고개', 127.075, 37.792),
                       (%s, '잠실광역환승센터', 127.100, 37.513)
                ON CONFLICT (station_id) DO UPDATE SET x = EXCLUDED.x, y = EXCLUDED.y
                """,
                (BOARD_STATION_ID, ALIGHT_G1300),
            )
            cur.execute(
                """
                INSERT INTO public.route_station (route_id, station_seq, station_id, is_turn_point)
                VALUES (%s, 13, %s, false), (%s, 30, %s, true)
                ON CONFLICT (route_id, station_seq) DO NOTHING
                """,
                (G1300, BOARD_STATION_ID, G1300, ALIGHT_G1300),
            )

            # G1300 위치 성공(차량 1대) + 1306 위치 성공(차량 0대 결과없음) + 덕현초교 도착 성공
            cur.execute(
                """
                INSERT INTO public.raw_poll (
                    jsonl_file, line_no, collected_at, api, route_id, ok,
                    http_status, result_code, mode, interval_sec, is_holiday
                )
                VALUES ('2099-03-04/raw_poll.jsonl', 1, %s, 'getBusLocationListv2', %s,
                        true, 200, '0', 'run', 10, false)
                RETURNING raw_poll_id
                """,
                (t_ok, G1300),
            )
            g1300_poll_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO public.bus_position (
                    raw_poll_id, item_index, collected_at, route_id, veh_id, plate_no,
                    station_seq, station_id, state_cd, remain_seat_cnt,
                    interval_sec, mode, is_holiday
                )
                VALUES (%s, 0, %s, %s, '235000777', '경기72바7777', 13, %s, 1, 4, 10, 'run', false)
                """,
                (g1300_poll_id, t_ok, G1300, BOARD_STATION_ID),
            )
            cur.execute(
                """
                INSERT INTO public.raw_poll (
                    jsonl_file, line_no, collected_at, api, route_id, ok,
                    http_status, result_code, mode, interval_sec, is_holiday
                )
                VALUES ('2099-03-04/raw_poll.jsonl', 2, %s, 'getBusLocationListv2', %s,
                        true, 200, '4', 'run', 30, false)
                """,
                (t_ok, R1306),
            )
            cur.execute(
                """
                INSERT INTO public.raw_poll (
                    jsonl_file, line_no, collected_at, api, station_id, ok,
                    http_status, result_code, mode, interval_sec, is_holiday
                )
                VALUES ('2099-03-04/raw_poll.jsonl', 3, %s, 'getBusArrivalListv2', %s,
                        true, 200, '0', 'run', 30, false)
                """,
                (t_ok, BOARD_STATION_ID),
            )

        # 1) 노선 지도 저장소 검증
        route_repo = PostgresRoutePositionRepository(url, require_ssl=require_ssl)
        stations = route_repo.load_route_stations(G1300)
        assert stations is not None
        assert stations.turn_seq == 30
        assert len(stations.stations) >= 2

        g1300_latest = route_repo.find_latest_positions(
            G1300, RT_DAY, lookback_days=7, include_trial=False
        )
        assert g1300_latest is not None
        assert len(g1300_latest.records) == 1
        assert g1300_latest.records[0].veh_id == "235000777"
        assert g1300_latest.records[0].remain_seat_cnt == 4

        # 차량 0대(result_code=4)도 최신 수집 시각은 반환되고 records 는 빈 튜플이어야 한다.
        r1306_latest = route_repo.find_latest_positions(
            R1306, RT_DAY, lookback_days=7, include_trial=False
        )
        assert r1306_latest is not None
        assert r1306_latest.records == ()

        # 2) DB 기반 수집 상태 저장소 + HealthService 검증
        status_repo = PostgresCollectorStatusRepository(
            url, require_ssl=require_ssl, clock=lambda: now
        )
        health_svc = HealthService(status_repo)
        health = health_svc.get_health(now)
        assert health.status == "ok"
        assert health.last_success_at == t_ok

        detail = health_svc.get_health_detail(now)
        assert detail.status == "ok"
        assert detail.collector.today.calls.location == 2
        assert detail.collector.today.calls.arrival == 1
        assert len(detail.collector.targets) == 3
    finally:
        _cleanup_rt_test(url, require_ssl)
