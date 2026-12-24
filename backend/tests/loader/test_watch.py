"""실시간 DB 증분 동기화 워커(`read_day_incremental`·`RealtimeDbSyncer`·`loader watch`) 테스트."""

import json
import shutil
from datetime import date, datetime
from pathlib import Path

from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_G1300
from app.core.settings import Settings
from app.loader.cli import EXIT_OK, EXIT_USAGE, main
from app.loader.jsonl import read_day_incremental
from app.loader.rows import LoadTargets
from app.loader.watch import RealtimeDbSyncer
from tests.loader.fakes import FIXTURE_DATA_DIR, FakeState, FakeStore, FakeWriter, InjectedFailure

G1300 = str(ROUTE_G1300.route_id)


def _location_line(collected_at: str, seats: int = 5) -> str:
    payload = {
        "collected_at": collected_at,
        "api": "getBusLocationListv2",
        "params": {"routeId": G1300},
        "ok": True,
        "http_status": 200,
        "mode": "run",
        "interval_sec": 10,
        "is_holiday": False,
        "body": {
            "response": {
                "msgHeader": {"resultCode": "0"},
                "msgBody": {
                    "busLocationList": [
                        {
                            "vehId": "235000359",
                            "plateNo": "경기72바1234",
                            "stationSeq": 12,
                            "stationId": "235000391",
                            "stateCd": 2,
                            "remainSeatCnt": seats,
                        }
                    ]
                },
            }
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _arrival_line(collected_at: str, seats: int = 3) -> str:
    payload = {
        "collected_at": collected_at,
        "api": "getBusArrivalListv2",
        "params": {"stationId": BOARD_STATION_ID},
        "ok": True,
        "http_status": 200,
        "mode": "run",
        "interval_sec": 30,
        "is_holiday": False,
        "body": {
            "response": {
                "msgHeader": {"resultCode": "0"},
                "msgBody": {
                    "busArrivalList": [
                        {
                            "routeId": G1300,
                            "stationId": BOARD_STATION_ID,
                            "vehId1": "235000359",
                            "plateNo1": "경기72바1234",
                            "predictTimeSec1": 300,
                            "predictTime1": 5,
                            "remainSeatCnt1": seats,
                            "locationNo1": 2,
                            "staOrder": 13,
                        }
                    ]
                },
            }
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def test_read_day_incremental_tracks_offset_and_waits_for_partial_line(tmp_path: Path) -> None:
    day = date(2026, 10, 8)
    day_dir = tmp_path / day.isoformat()
    day_dir.mkdir(parents=True)
    path = day_dir / "raw_poll.jsonl"

    line1 = _location_line("2026-10-08T07:00:00+09:00", seats=5)
    line2 = _arrival_line("2026-10-08T07:00:10+09:00", seats=3)
    # 두 번째 줄은 줄바꿈 없이 쓰는 중인 상태로 둔다.
    path.write_bytes((line1 + "\n" + line2[:30]).encode("utf-8"))

    targets = LoadTargets.from_settings()
    first = read_day_incremental(tmp_path, day, include_trial=True, targets=targets)
    assert len(first.batch.lines) == 1
    assert first.batch.lines[0].raw_poll.line_no == 1
    assert first.batch.stats.partial_last_lines == 1
    assert first.next_line_no == 2

    # 쓰는 중이던 두 번째 줄이 완성됐다.
    with path.open("ab") as fp:
        fp.write((line2[30:] + "\n").encode("utf-8"))

    second = read_day_incremental(
        tmp_path,
        day,
        start_offset=first.next_offset,
        start_line_no=first.next_line_no,
        include_trial=True,
        targets=targets,
    )
    assert len(second.batch.lines) == 1
    assert second.batch.lines[0].raw_poll.line_no == 2
    assert second.batch.lines[0].arrivals[0].remain_seat_cnt == 3
    assert second.next_line_no == 3
    assert second.reset is False


def test_realtime_syncer_syncs_reference_and_incremental_lines(tmp_path: Path) -> None:
    day = date(2026, 10, 8)
    shutil.copytree(FIXTURE_DATA_DIR / "reference", tmp_path / "reference")
    day_dir = tmp_path / day.isoformat()
    day_dir.mkdir(parents=True)
    path = day_dir / "raw_poll.jsonl"
    path.write_text(_location_line("2026-10-08T07:00:00+09:00") + "\n", encoding="utf-8")

    state = FakeState()
    syncer = RealtimeDbSyncer(
        data_dir=tmp_path,
        targets=LoadTargets.from_settings(),
        store_factory=lambda: FakeStore(state),
        clock=lambda: datetime(2026, 10, 8, 7, 1, 0, tzinfo=KST),
    )

    # 1차 틱: 기준정보 + 첫 줄 적재
    tick1 = syncer.sync_once()
    assert tick1.error is None
    assert tick1.reference_synced is True
    assert tick1.lines_written == 1
    assert tick1.positions_inserted == 1
    assert len(state.routes) > 0

    # 2차 틱: 새 줄 없으면 DB 쓰기 없이 0건
    tick2 = syncer.sync_once()
    assert tick2.error is None
    assert tick2.reference_synced is False
    assert tick2.lines_written == 0

    # 3차 틱: 도착 줄 추가 → 증분 적재
    with path.open("a", encoding="utf-8") as fp:
        fp.write(_arrival_line("2026-10-08T07:01:00+09:00") + "\n")
    tick3 = syncer.sync_once()
    assert tick3.error is None
    assert tick3.lines_written == 1
    assert tick3.arrivals_inserted == 1
    syncer.close()


def test_realtime_syncer_does_not_advance_cursor_on_db_failure(tmp_path: Path) -> None:
    day = date(2026, 10, 8)
    day_dir = tmp_path / day.isoformat()
    day_dir.mkdir(parents=True)
    path = day_dir / "raw_poll.jsonl"
    path.write_text(_location_line("2026-10-08T07:00:00+09:00") + "\n", encoding="utf-8")

    state = FakeState()
    should_fail = True

    def factory() -> FakeStore:
        return FakeStore(state, fail_on="bus_position" if should_fail else None)

    syncer = RealtimeDbSyncer(
        data_dir=tmp_path,
        targets=LoadTargets.from_settings(),
        store_factory=factory,
        sync_reference=False,
        clock=lambda: datetime(2026, 10, 8, 7, 1, 0, tzinfo=KST),
    )

    failed = syncer.sync_once()
    assert failed.error == InjectedFailure.__name__
    assert len(state.raw_polls) == 0

    # 다음 주기 복구 시 커서가 전진하지 않았으므로 같은 줄이 정상 적재된다.
    should_fail = False
    recovered = syncer.sync_once()
    assert recovered.error is None
    assert recovered.lines_written == 1
    assert recovered.positions_inserted == 1
    syncer.close()


def test_loader_watch_cli_once_and_usage_errors(tmp_path: Path) -> None:
    state = FakeState()
    out: list[str] = []
    err: list[str] = []

    bad_rc = main(
        ["watch", "--interval-sec", "1", "--data-dir", str(tmp_path)],
        settings=Settings(_env_file=None),
        store_factory=lambda: FakeStore(state),
        out=out.append,
        err=err.append,
    )
    assert bad_rc == EXIT_USAGE

    ok_rc = main(
        ["watch", "--once", "--no-reference", "--data-dir", str(tmp_path)],
        settings=Settings(_env_file=None),
        store_factory=lambda: FakeStore(state),
        out=out.append,
        err=err.append,
    )
    assert ok_rc == EXIT_OK
    assert FakeWriter is not None
