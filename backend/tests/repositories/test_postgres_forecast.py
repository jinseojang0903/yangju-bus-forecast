"""PostgresForecastRepository 통합 테스트(LOADER_TEST_DATABASE_URL 환경변수 있을 때 실행).

GitHub Actions CI 의 PostgreSQL 17 서비스 컨테이너에서 자동으로 실행되어
실데이터 예보(stations → routes → snapshot 영속화 → find_snapshot 복원 → llm_log 저장)
전 경로가 0001_init.sql 의 모든 CHECK/FK 제약과 일치하는지 검증한다.
"""

import os
from datetime import date, datetime, timedelta

import psycopg
import pytest

from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_1306, ROUTE_G1300
from app.core.rules import CASE_FEATURE_RULE_VERSION, LABEL_RULE_VERSION, RULES_VERSION
from app.core.settings import Settings
from app.loader.store import connect_kwargs
from app.repositories.postgres import PostgresForecastRepository
from app.repositories.reports import PostgresReportRepository

INTEGRATION_URL_ENV = "LOADER_TEST_DATABASE_URL"
MARKER_TABLE = "public._loader_test_marker"
G1300 = str(ROUTE_G1300.route_id)
R1306 = str(ROUTE_1306.route_id)
ALIGHT_G1300 = "123000611"
ALIGHT_1306 = "123000002"
TEST_DAY = date(2099, 1, 7)  # 수요일(평일)
HIST_DAY = date(2099, 1, 6)  # 화요일(평일)


@pytest.fixture
def pg_repo() -> PostgresForecastRepository:
    url = os.environ.get(INTEGRATION_URL_ENV, "").strip()
    if not url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 없어 Postgres 저장소 통합 시험을 건너뛴다")
    configured = Settings().database_url.get_secret_value().strip()
    if configured and configured == url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 운영 DATABASE_URL 과 같아 건너뛴다")
    require_ssl = os.environ.get("LOADER_TEST_REQUIRE_SSL", "1") != "0"
    with psycopg.connect(url, **connect_kwargs(url, require_ssl=require_ssl)) as conn:
        row = conn.execute("SELECT to_regclass(%s) IS NOT NULL", (MARKER_TABLE,)).fetchone()
    if row is None or row[0] is not True:
        pytest.skip(f"시험 DB 표시 테이블 {MARKER_TABLE} 이 없어 건너뛴다")

    now = datetime(2099, 1, 7, 7, 31, 0, tzinfo=KST)
    _seed_test_data(url, require_ssl)
    repo = PostgresForecastRepository(url, require_ssl=require_ssl, clock=lambda: now)
    try:
        yield repo
    finally:
        repo.close()
        _cleanup_test_data(url, require_ssl)


def _cleanup_test_data(url: str, require_ssl: bool) -> None:
    kwargs = connect_kwargs(url, require_ssl=require_ssl)
    kwargs["autocommit"] = False
    with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM public.llm_log WHERE model = 'test-pg-model'")
        cur.execute(
            "DELETE FROM public.forecast_group WHERE computed_at >= %s",
            (datetime(2099, 1, 1, tzinfo=KST),),
        )
        cur.execute(
            "DELETE FROM public.publish_decision WHERE decided_at >= %s",
            (datetime(2099, 1, 1, tzinfo=KST),),
        )
        cur.execute("DELETE FROM public.case_feature WHERE service_date >= %s", (date(2099, 1, 1),))
        cur.execute("DELETE FROM public.trip WHERE service_date >= %s", (date(2099, 1, 1),))
        cur.execute(
            "DELETE FROM public.bus_arrival WHERE raw_poll_id IN "
            "(SELECT raw_poll_id FROM public.raw_poll WHERE jsonl_file LIKE '2099-01-%')"
        )
        cur.execute(
            "DELETE FROM public.bus_position WHERE raw_poll_id IN "
            "(SELECT raw_poll_id FROM public.raw_poll WHERE jsonl_file LIKE '2099-01-%')"
        )
        cur.execute("DELETE FROM public.raw_poll WHERE jsonl_file LIKE '2099-01-%'")
        cur.execute("DELETE FROM public.service_day WHERE service_date >= %s", (date(2099, 1, 1),))


def _seed_test_data(url: str, require_ssl: bool) -> None:
    _cleanup_test_data(url, require_ssl)
    kwargs = connect_kwargs(url, require_ssl=require_ssl)
    kwargs["autocommit"] = False
    with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
        # 기준정보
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
            INSERT INTO public.station (station_id, station_name, mobile_no)
            VALUES (%s, '덕현초교.덕고개', '39624'),
                   (%s, '잠실광역환승센터', '24001'),
                   (%s, '잠실역.잠실대교남단(중)', '24002')
            ON CONFLICT (station_id) DO NOTHING
            """,
            (BOARD_STATION_ID, ALIGHT_G1300, ALIGHT_1306),
        )
        cur.execute(
            """
            INSERT INTO public.route_station (route_id, station_seq, station_id, is_turn_point)
            VALUES (%s, 13, %s, false), (%s, 30, %s, true),
                   (%s, 11, %s, false), (%s, 26, %s, true)
            ON CONFLICT (route_id, station_seq) DO NOTHING
            """,
            (
                G1300,
                BOARD_STATION_ID,
                G1300,
                ALIGHT_G1300,
                R1306,
                BOARD_STATION_ID,
                R1306,
                ALIGHT_1306,
            ),
        )
        cur.execute(
            """
            INSERT INTO public.service_day (service_date, is_weekday, is_holiday, operation_kind)
            VALUES (%s, true, false, 'regular'), (%s, true, false, 'regular')
            ON CONFLICT (service_date) DO NOTHING
            """,
            (HIST_DAY, TEST_DAY),
        )

        # 과거 사례 22건(18건 0석) — G1300 10분 전
        for i in range(22):
            trip_key = f"{HIST_DAY.isoformat()}_{G1300}_{5000 + i}_1"
            ref_at = datetime(2099, 1, 6, 7, 0, tzinfo=KST) + timedelta(minutes=i)
            confirmed_at = ref_at + timedelta(minutes=10)
            cur.execute(
                """
                INSERT INTO public.trip (
                    trip_key, service_date, route_id, veh_id, trip_index,
                    start_at, end_at, first_seq, last_seq, record_count, is_trial, is_holiday
                )
                VALUES (%s, %s, %s, %s, 1, %s, %s, 10, 13, 4, false, false)
                RETURNING trip_id
                """,
                (trip_key, HIST_DAY, G1300, str(5000 + i), ref_at, confirmed_at),
            )
            trip_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO public.trip_label (
                    trip_id, station_id, target_seq, grade, label,
                    last_seat, evidence_at, confirmed_at, rule_version
                )
                VALUES (%s, %s, 13, 'strict', %s, %s, %s, %s, %s)
                """,
                (
                    trip_id,
                    BOARD_STATION_ID,
                    1 if i < 18 else 0,
                    0 if i < 18 else 5,
                    confirmed_at - timedelta(seconds=20),
                    confirmed_at,
                    LABEL_RULE_VERSION,
                ),
            )
            cur.execute(
                """
                INSERT INTO public.case_feature (
                    trip_key, service_date, route_id, station_id, lead_time_min,
                    reference_at, reference_basis, seats, headway_min, computable, rule_version
                )
                VALUES (%s, %s, %s, %s, 10, %s, 'actual_arrival', 3, 5.00, true, %s)
                """,
                (trip_key, HIST_DAY, G1300, BOARD_STATION_ID, ref_at, CASE_FEATURE_RULE_VERSION),
            )

        # 실시간 위치 기록 (앞차 200, 내차 100) + 도착 예상 기록
        cur.execute(
            """
            INSERT INTO public.raw_poll (
                jsonl_file, line_no, collected_at, api, route_id, ok, mode, is_holiday
            )
            VALUES (
                '2099-01-07/raw_poll.jsonl', 1, %s,
                'getBusLocationListv2', %s, true, 'run', false
            )
            RETURNING raw_poll_id
            """,
            (datetime(2099, 1, 7, 7, 30, tzinfo=KST), G1300),
        )
        loc_poll_id = cur.fetchone()[0]
        pos_points = [
            (0, datetime(2099, 1, 7, 7, 15, tzinfo=KST), "200", 10, 8),
            (1, datetime(2099, 1, 7, 7, 20, tzinfo=KST), "200", 11, 6),
            (2, datetime(2099, 1, 7, 7, 25, tzinfo=KST), "200", 12, 2),
            (3, datetime(2099, 1, 7, 7, 20, tzinfo=KST), "100", 10, 6),
            (4, datetime(2099, 1, 7, 7, 25, tzinfo=KST), "100", 11, 4),
            (5, datetime(2099, 1, 7, 7, 30, tzinfo=KST), "100", 12, 3),
        ]
        for idx, moment, veh, seq, seats in pos_points:
            cur.execute(
                """
                INSERT INTO public.bus_position (
                    raw_poll_id, item_index, collected_at, route_id, veh_id, plate_no,
                    station_seq, state_cd, remain_seat_cnt, interval_sec, mode, is_holiday
                )
                VALUES (%s, %s, %s, %s, %s, '경기77바1001', %s, 0, %s, 10, 'run', false)
                """,
                (loc_poll_id, idx, moment, G1300, veh, seq, seats),
            )

        # 도착 예상: 07:30:30 기준 570초(9분 30초) 뒤 = 07:40:00 도착
        cur.execute(
            """
            INSERT INTO public.raw_poll (
                jsonl_file, line_no, collected_at, api, station_id, ok, mode, is_holiday
            )
            VALUES (
                '2099-01-07/raw_poll.jsonl', 2, %s,
                'getBusArrivalListv2', %s, true, 'run', false
            )
            RETURNING raw_poll_id
            """,
            (datetime(2099, 1, 7, 7, 30, 30, tzinfo=KST), BOARD_STATION_ID),
        )
        arr_poll_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO public.bus_arrival (
                raw_poll_id, route_id, arrival_rank, item_index, collected_at,
                station_id, veh_id, plate_no, predict_time_sec, remain_seat_cnt
            )
            VALUES (%s, %s, 1, 0, %s, %s, '100', '경기77바1001', 570, 3)
            """,
            (arr_poll_id, G1300, datetime(2099, 1, 7, 7, 30, 30, tzinfo=KST), BOARD_STATION_ID),
        )
        # 공개 판정: 10분 전 passed
        cur.execute(
            """
            INSERT INTO public.publish_decision (
                route_id, station_id, lead_time_min, decision_status, decided_at,
                field_match_rate, calibration_error, alert_recall, alert_precision,
                brier, brier_baseline, sample_count, eval_period_start, eval_period_end,
                rules_version
            )
            VALUES (%s, %s, 10, 'passed', %s, 0.95, 0.04, 0.88, 0.85, 0.14, 0.21,
                    22, %s, %s, %s)
            """,
            (
                G1300,
                BOARD_STATION_ID,
                datetime(2099, 1, 6, 12, 0, tzinfo=KST),
                HIST_DAY,
                HIST_DAY,
                RULES_VERSION,
            ),
        )


def test_postgres_repository_end_to_end(pg_repo: PostgresForecastRepository) -> None:
    stations = pg_repo.list_stations()
    assert len(stations) == 1
    assert stations[0].station_id == BOARD_STATION_ID

    routes = pg_repo.get_station_routes(BOARD_STATION_ID)
    assert routes is not None
    assert [r.route_name for r in routes.destinations[0].routes] == ["1306", "G1300"]

    snapshot = pg_repo.get_snapshot(BOARD_STATION_ID, "jamsil", "08:30")
    assert snapshot is not None
    assert snapshot.service.state == "in_service"
    assert len(snapshot.buses) == 1
    bus = snapshot.buses[0]
    assert bus.route_id == G1300
    assert bus.selected_lead_time_min == 10
    f10 = next(f for f in bus.forecasts if f.lead_time_min == 10)
    assert f10.status == "ok"
    assert f10.n == 22 and f10.k == 18
    assert f10.no_seat_probability == round(18 / 22, 4)
    assert f10.risk_level == "high"
    assert f10.preliminary is False

    # find_snapshot 으로 저장된 스냅샷이 그대로 복원되어야 한다.
    restored = pg_repo.find_snapshot(snapshot.snapshot_id)
    assert restored is not None
    assert restored.snapshot_id == snapshot.snapshot_id
    assert restored.buses[0].selected_lead_time_min == 10
    assert restored.buses[0].forecasts[1].no_seat_probability == f10.no_seat_probability

    # llm_log 영속화 및 일일 호출 수 집계 확인
    pg_repo.save_llm_log(
        kind="explanation",
        forecast_group_id=snapshot.snapshot_id,
        model="test-pg-model",
        latency_ms=420,
        checks={
            "json_format": True,
            "values_match": True,
            "snapshot_time_match": True,
            "no_assertive_words": True,
            "max_three_sentences": True,
        },
        is_fallback=False,
        fallback_reason=None,
    )
    assert pg_repo.count_llm_calls_today(datetime.now(KST)) >= 1

    # PostgresReportRepository 실측 집계 쿼리 실행 검증
    url = os.environ[INTEGRATION_URL_ENV].strip()
    require_ssl = os.environ.get("LOADER_TEST_REQUIRE_SSL", "1") != "0"
    report = PostgresReportRepository(url, require_ssl=require_ssl).get_summary()
    assert report.is_sample_data is False
    assert report.station_id == BOARD_STATION_ID
    assert any(b.route_name == "G1300" and b.zero_seat_trips == 18 for b in report.time_bins)
