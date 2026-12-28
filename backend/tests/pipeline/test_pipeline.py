"""파생 테이블 파이프라인(`app.pipeline`) 단위 테스트 및 PostgreSQL 17 통합 테스트."""

import os
from datetime import date, datetime, time, timedelta

import psycopg
import pytest

from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_1306, ROUTE_G1300
from app.core.rules import STATE_ARRIVED, STATE_DEPARTED
from app.core.settings import Settings
from app.labeling.records import PositionRecord
from app.labeling.trips import build_trips
from app.loader.cli import EXIT_OK, EXIT_USAGE
from app.loader.store import connect_kwargs
from app.pipeline.builder import (
    DayPipelineResult,
    PipelineSummary,
    PostgresPipelineBuilder,
)
from app.pipeline.cli import main, next_weekday_run_at, parse_run_at
from app.pipeline.segment import SegmentScope, compute_segment_times
from tests.loader.fakes import FakeState, FakeStore

INTEGRATION_URL_ENV = "LOADER_TEST_DATABASE_URL"
MARKER_TABLE = "public._loader_test_marker"
G1300 = str(ROUTE_G1300.route_id)
R1306 = str(ROUTE_1306.route_id)
ALIGHT_G1300 = "123000611"
ALIGHT_1306 = "123000002"
PIPE_DAY = date(2099, 2, 4)  # 수요일(평일)


def _pos(
    moment: datetime,
    *,
    route_id: str = G1300,
    veh_id: str = "235000101",
    seq: int,
    state_cd: int = STATE_ARRIVED,
    seats: int | None = 5,
) -> PositionRecord:
    return PositionRecord(
        collected_at=moment,
        route_id=route_id,
        veh_id=veh_id,
        plate_no="경기72바1111",
        station_seq=seq,
        station_id=None,
        state_cd=state_cd,
        remain_seat_cnt=seats,
        route_type_cd=None,
        mode="run",
        interval_sec=10,
        is_holiday=False,
    )


def test_compute_segment_times_uses_departure_and_turn_arrival() -> None:
    t0 = datetime(2026, 10, 8, 7, 20, 0, tzinfo=KST)
    trips = build_trips(
        [
            _pos(t0, seq=13, state_cd=STATE_ARRIVED, seats=2),
            _pos(t0 + timedelta(seconds=30), seq=13, state_cd=STATE_DEPARTED, seats=0),
            # 30분 미만 간격의 중간 정류장 관측이 있어야 같은 운행편으로 유지된다.
            _pos(t0 + timedelta(minutes=20), seq=22, state_cd=STATE_ARRIVED, seats=0),
            _pos(t0 + timedelta(minutes=42, seconds=30), seq=30, state_cd=STATE_ARRIVED, seats=0),
        ]
    )
    scopes = {
        G1300: SegmentScope(
            route_id=G1300,
            from_seq=13,
            from_station_id=BOARD_STATION_ID,
            to_seq=30,
            to_station_id=ALIGHT_G1300,
        )
    }

    rows = compute_segment_times(trips, scopes)
    assert len(rows) == 1
    assert rows[0].duration_sec == 42 * 60
    assert rows[0].time_bin == "07:00"
    assert rows[0].from_station_id == BOARD_STATION_ID
    assert rows[0].to_station_id == ALIGHT_G1300


def test_compute_segment_times_ignores_unallowed_scope() -> None:
    t0 = datetime(2026, 10, 8, 7, 20, 0, tzinfo=KST)
    trips = build_trips(
        [
            _pos(t0, seq=13, state_cd=STATE_DEPARTED, seats=0),
            _pos(t0 + timedelta(minutes=30), seq=30, state_cd=STATE_ARRIVED, seats=0),
        ]
    )
    bad_scopes = {
        G1300: SegmentScope(
            route_id=G1300,
            from_seq=13,
            from_station_id=BOARD_STATION_ID,
            to_seq=30,
            to_station_id="999999999",
        )
    }
    assert compute_segment_times(trips, bad_scopes) == []


def test_next_weekday_run_at_skips_weekend() -> None:
    run_at = parse_run_at("10:30")
    # 금요일 10:00 → 같은 날 10:30
    fri_before = datetime(2026, 10, 9, 10, 0, 0, tzinfo=KST)
    assert next_weekday_run_at(fri_before, run_at) == datetime(2026, 10, 9, 10, 30, 0, tzinfo=KST)
    # 금요일 10:30 이후 → 다음 주 월요일 10:30
    fri_after = datetime(2026, 10, 9, 10, 35, 0, tzinfo=KST)
    assert next_weekday_run_at(fri_after, run_at) == datetime(2026, 10, 12, 10, 30, 0, tzinfo=KST)


def test_pipeline_cli_build_and_daemon_once() -> None:
    class _FakeBuilder:
        def __init__(self) -> None:
            self.called_days: list[date] = []

        def build_days(self, days: list[date], *, include_eval: bool = True) -> PipelineSummary:
            self.called_days.extend(days)
            return PipelineSummary(
                days=tuple(DayPipelineResult(d, 2, 2, 1, 6, 6 if include_eval else 0) for d in days)
            )

    builder = _FakeBuilder()
    out: list[str] = []
    err: list[str] = []

    rc = main(
        ["build", "--today", "--skip-eval"],
        settings=Settings(_env_file=None),
        store_factory=lambda: FakeStore(FakeState()),
        builder_factory=lambda: builder,  # type: ignore[return-value]
        clock=lambda: datetime(2026, 10, 8, 10, 30, tzinfo=KST),
        out=out.append,
        err=err.append,
    )
    assert rc == EXIT_OK
    assert builder.called_days == [date(2026, 10, 8)]
    assert any("eval=0" in line for line in out)

    bad_rc = main(
        ["build", "--from", "2026-10-10", "--to", "2026-10-08"],
        settings=Settings(_env_file=None),
        store_factory=lambda: FakeStore(FakeState()),
        builder_factory=lambda: builder,  # type: ignore[return-value]
        out=out.append,
        err=err.append,
    )
    assert bad_rc == EXIT_USAGE


def _cleanup_pipeline_test(url: str, require_ssl: bool) -> None:
    kwargs = connect_kwargs(url, require_ssl=require_ssl)
    kwargs["autocommit"] = False
    with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM public.eval_forecast WHERE service_date = %s", (PIPE_DAY,))
        cur.execute("DELETE FROM public.case_feature WHERE service_date = %s", (PIPE_DAY,))
        cur.execute("DELETE FROM public.trip WHERE service_date = %s", (PIPE_DAY,))
        cur.execute(
            "DELETE FROM public.bus_position WHERE raw_poll_id IN "
            "(SELECT raw_poll_id FROM public.raw_poll WHERE jsonl_file LIKE '2099-02-%')"
        )
        cur.execute("DELETE FROM public.raw_poll WHERE jsonl_file LIKE '2099-02-%'")
        cur.execute("DELETE FROM public.service_day WHERE service_date = %s", (PIPE_DAY,))


def test_postgres_pipeline_builder_end_to_end_and_idempotent() -> None:
    url = os.environ.get(INTEGRATION_URL_ENV, "").strip()
    if not url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 없어 Postgres 파이프라인 통합 시험을 건너뛴다")
    configured = Settings().database_url.get_secret_value().strip()
    if configured and configured == url:
        pytest.skip(f"{INTEGRATION_URL_ENV} 가 운영 DATABASE_URL 과 같아 건너뛴다")
    require_ssl = os.environ.get("LOADER_TEST_REQUIRE_SSL", "1") != "0"
    with psycopg.connect(url, **connect_kwargs(url, require_ssl=require_ssl)) as conn:
        marker = conn.execute("SELECT to_regclass(%s) IS NOT NULL", (MARKER_TABLE,)).fetchone()
    if marker is None or marker[0] is not True:
        pytest.skip(f"시험 DB 표시 테이블 {MARKER_TABLE} 이 없어 건너뛴다")

    _cleanup_pipeline_test(url, require_ssl)
    try:
        kwargs = connect_kwargs(url, require_ssl=require_ssl)
        kwargs["autocommit"] = False
        base = datetime.combine(PIPE_DAY, time(7, 0, 0), tzinfo=KST)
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
                       (%s, '잠실광역환승센터', 127.100, 37.513),
                       (%s, '잠실역.잠실대교남단(중)', 127.101, 37.514)
                ON CONFLICT (station_id) DO UPDATE SET x = EXCLUDED.x, y = EXCLUDED.y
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
                INSERT INTO public.service_day
                    (service_date, is_weekday, is_holiday, operation_kind)
                VALUES (%s, true, false, 'regular')
                ON CONFLICT (service_date) DO NOTHING
                """,
                (PIPE_DAY,),
            )

            # 앞차(v1)·대상 차(v2): 직전(12) 출발 → 덕현초교(13) → 중간(22) → 잠실(30) 도착
            snapshots = [
                # (line_no, offset_min, veh_id, seq, state_cd, seats)
                (1, 0, "235000001", 8, 1, 8),
                (2, 5, "235000001", 10, 1, 4),
                (3, 10, "235000001", 12, 2, 1),
                (4, 15, "235000001", 13, 2, 0),
                (5, 35, "235000001", 22, 1, 0),
                (6, 55, "235000001", 30, 1, 0),
                (7, 10, "235000002", 8, 1, 6),
                (8, 15, "235000002", 10, 1, 3),
                (9, 20, "235000002", 12, 2, 0),
                (10, 25, "235000002", 13, 2, 0),
                (11, 45, "235000002", 22, 1, 0),
                (12, 68, "235000002", 30, 1, 0),
            ]
            for line_no, offset_min, veh_id, seq, state_cd, seats in snapshots:
                ts = base + timedelta(minutes=offset_min)
                cur.execute(
                    """
                    INSERT INTO public.raw_poll (
                        jsonl_file, line_no, collected_at, api, route_id, ok,
                        http_status, result_code, mode, interval_sec, is_holiday
                    )
                    VALUES ('2099-02-04/raw_poll.jsonl', %s, %s, 'getBusLocationListv2', %s,
                            true, 200, '0', 'run', 10, false)
                    RETURNING raw_poll_id
                    """,
                    (line_no, ts, G1300),
                )
                poll_id = cur.fetchone()[0]
                cur.execute(
                    """
                    INSERT INTO public.bus_position (
                        raw_poll_id, item_index, collected_at, route_id, veh_id, plate_no,
                        station_seq, state_cd, remain_seat_cnt, interval_sec, mode, is_holiday
                    )
                    VALUES (%s, 0, %s, %s, %s, '경기72바9999', %s, %s, %s, 10, 'run', false)
                    """,
                    (poll_id, ts, G1300, veh_id, seq, state_cd, seats),
                )

        builder = PostgresPipelineBuilder(url, require_ssl=require_ssl)
        before = builder.fetch_day_statuses(PIPE_DAY, PIPE_DAY)
        assert [status.day for status in before] == [PIPE_DAY]
        assert before[0].newest_trip_end_at is None
        assert before[0].needs_build is True

        # 평가를 빼고 계산한 날은 평가만 남은 날로 본다.
        builder.build_days([PIPE_DAY], include_eval=False)
        unevaluated = builder.fetch_day_statuses(PIPE_DAY, PIPE_DAY)[0]
        assert unevaluated.needs_build is False
        assert unevaluated.has_eval_targets is True
        assert unevaluated.needs_eval(None) is True

        first = builder.build_days([PIPE_DAY], include_eval=True)
        assert first.trips_total == 2
        assert first.labels_total == 2
        assert first.segments_total == 2
        assert first.features_total == 6  # 2 trips × 3 lead times
        assert first.evals_total == 6

        # 두 번째 실행해도 멱등하게 같은 건수로 성공한다.
        second = builder.build_days([PIPE_DAY], include_eval=True)
        assert second.trips_total == 2
        assert second.labels_total == 2
        assert second.segments_total == 2
        assert second.features_total == 6
        assert second.evals_total == 6

        after = builder.fetch_day_statuses(PIPE_DAY, PIPE_DAY)
        assert after[0].newest_trip_end_at == after[0].newest_position_at
        assert after[0].evaluated_at is not None
        assert after[0].needs_build is False
        assert after[0].needs_eval(after[0].labeled_at) is False

        # 계산한 뒤에 들어온 위치 기록이 있으면 다시 계산할 날로 본다.
        with psycopg.connect(url, **kwargs) as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.bus_position (
                    raw_poll_id, item_index, collected_at, route_id, veh_id, plate_no,
                    station_seq, state_cd, remain_seat_cnt, interval_sec, mode, is_holiday
                )
                SELECT raw_poll_id, 1, collected_at + interval '1 minute', route_id, '235000002',
                       '경기72바9999', 31, 1, 0, 10, 'run', false
                FROM public.raw_poll
                WHERE jsonl_file = '2099-02-04/raw_poll.jsonl' AND line_no = 12
                """
            )
        late = builder.fetch_day_statuses(PIPE_DAY, PIPE_DAY)
        assert late[0].needs_build is True
    finally:
        _cleanup_pipeline_test(url, require_ssl)
