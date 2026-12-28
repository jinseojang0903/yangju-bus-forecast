"""일일 배치의 빠진 날 보충과 실패 재시도(DB 없이 가짜 저장소로 시험)."""

import os
import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.core.gbis_catalog import KST
from app.core.settings import Settings
from app.loader.cli import EXIT_CONFIG_MISSING, EXIT_LOAD_FAILED, EXIT_OK, EXIT_USAGE
from app.pipeline import catch_up
from app.pipeline.builder import DayPipelineResult, PipelineSummary
from app.pipeline.catch_up import RETRY_DELAYS_SEC, run_with_retry
from app.pipeline.cli import main
from app.pipeline.day_status import DayStatus
from tests.loader.fakes import FakeState, FakeStore

THU = date(2026, 10, 8)
MON = date(2026, 10, 12)  # 10-09 한글날, 10-10·11 주말
TUE = date(2026, 10, 13)
RUN_AT = datetime(2026, 10, 13, 10, 30, tzinfo=KST)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def _built(day: date, *, computed_at: datetime | None = None) -> DayStatus:
    done_at = computed_at or _at(day, 10, 30)
    return DayStatus(day, _at(day, 10), _at(day, 10), done_at, done_at, True)


def _missing(day: date) -> DayStatus:
    return DayStatus(day, _at(day, 10), None, None, None, False)


class FakeBuilder:
    """계산하면 그날 상태가 '완료'로 바뀌는 가짜 계산기. failures 만큼 그날 계산이 실패한다."""

    def __init__(
        self, statuses: Sequence[DayStatus], failures: dict[date, int] | None = None
    ) -> None:
        self.statuses = {status.day: status for status in statuses}
        self.failures = dict(failures or {})
        self.built: list[date] = []
        self._computed_at = RUN_AT

    def fetch_day_statuses(self, since: date, until: date) -> list[DayStatus]:
        return [s for day, s in sorted(self.statuses.items()) if since <= day <= until]

    def build_days(self, days: Sequence[date], *, include_eval: bool = True) -> PipelineSummary:
        for day in days:
            if self.failures.get(day, 0) > 0:
                self.failures[day] -= 1
                raise ConnectionError("password=should-not-be-printed")
            self.built.append(day)
            self._computed_at += timedelta(seconds=1)
            old = self.statuses[day]
            self.statuses[day] = replace(
                old,
                newest_trip_end_at=old.newest_position_at,
                labeled_at=self._computed_at,
                evaluated_at=self._computed_at if include_eval else old.evaluated_at,
                has_eval_targets=True,
            )
        return PipelineSummary(days=tuple(DayPipelineResult(d, 1, 1, 1, 3, 3) for d in days))


class RecordingStop(threading.Event):
    """실제로 기다리지 않고 대기 시간만 적는다. stop_after 번째 대기에서 종료 신호를 준다."""

    def __init__(self, stop_after: int | None = None) -> None:
        super().__init__()
        self.waits: list[float] = []
        self._stop_after = stop_after

    def wait(self, timeout: float | None = None) -> bool:
        self.waits.append(timeout or 0.0)
        if self._stop_after is not None and len(self.waits) >= self._stop_after:
            self.set()
        return self.is_set()


def _run(
    argv: list[str],
    builder: FakeBuilder,
    *,
    now: datetime = RUN_AT,
    stop: threading.Event | None = None,
) -> tuple[int, list[str], list[str]]:
    out: list[str] = []
    err: list[str] = []
    exit_code = main(
        argv,
        settings=Settings(_env_file=None),
        store_factory=lambda: FakeStore(FakeState()),
        builder_factory=lambda: builder,  # type: ignore[return-value]
        clock=lambda: now,
        stop_event=stop or RecordingStop(),
        out=out.append,
        err=err.append,
    )
    return exit_code, out, err


# ---------------------------------------------------------------------------
# 다시 계산할지 판단
# ---------------------------------------------------------------------------
def test_needs_build_when_positions_were_added_after_build() -> None:
    assert _missing(MON).needs_build is True
    assert _built(MON).needs_build is False
    assert replace(_built(MON), newest_position_at=_at(MON, 10, 14)).needs_build is True


def test_needs_eval_when_missing_or_older_than_labels() -> None:
    built = _built(MON)
    assert built.needs_eval(None) is False
    assert built.needs_eval(_at(MON, 10, 30)) is False  # 같은 시각은 최신으로 본다
    assert built.needs_eval(_at(TUE, 10, 50)) is True
    assert replace(built, evaluated_at=None).needs_eval(None) is True
    assert replace(built, labeled_at=_at(MON, 11)).needs_eval(None) is True


def test_needs_eval_is_false_without_eval_targets() -> None:
    holiday = replace(_built(MON), evaluated_at=None, has_eval_targets=False)
    assert holiday.needs_eval(_at(TUE, 10, 50)) is False


# ---------------------------------------------------------------------------
# daily: 보충
# ---------------------------------------------------------------------------
def test_daily_fills_missed_day_and_today() -> None:
    builder = FakeBuilder([_built(THU), _missing(MON), _missing(TUE)])
    exit_code, out, err = _run(["daily", "--skip-load"], builder)
    assert exit_code == EXIT_OK
    assert builder.built == [MON, TUE]
    assert "[2026-10-12] 지난 날짜를 다시 계산한다" in out
    assert err == []


def test_filling_earlier_day_refreshes_later_evaluations() -> None:
    builder = FakeBuilder([_built(THU), _missing(MON), _built(TUE)])
    exit_code, _, _ = _run(["daily", "--skip-load"], builder)
    assert exit_code == EXIT_OK
    assert builder.built == [MON, TUE]


def test_daily_resumes_evaluation_left_outdated_by_interrupted_run() -> None:
    # MON 을 화요일에 채운 직후 서버가 꺼져, TUE 평가가 MON 사례 없이 남은 상태.
    refilled = _built(MON, computed_at=_at(TUE, 10, 50))
    builder = FakeBuilder([_built(THU), refilled, _built(TUE)])
    _run(["daily", "--skip-load"], builder)
    assert builder.built == [TUE]


def test_skip_eval_does_not_repeat_and_next_daily_fills_evaluation() -> None:
    builder = FakeBuilder([_missing(MON), _missing(TUE)])
    _run(["daily", "--skip-load", "--skip-eval"], builder)
    _run(["daily", "--skip-load", "--skip-eval"], builder)
    assert builder.built == [MON, TUE]
    _run(["daily", "--skip-load"], builder)
    assert builder.built == [MON, TUE, MON, TUE]
    _run(["daily", "--skip-load"], builder)
    assert builder.built == [MON, TUE, MON, TUE]


def test_daily_does_nothing_when_already_built() -> None:
    builder = FakeBuilder([_built(MON), _built(TUE)])
    exit_code, out, _ = _run(["daily", "--skip-load"], builder)
    assert exit_code == EXIT_OK
    assert builder.built == []
    assert any("새로 계산할 날짜가 없다" in line for line in out)


def test_daily_ignores_days_outside_catch_up_window() -> None:
    builder = FakeBuilder([_missing(THU), _missing(TUE)])
    exit_code, _, _ = _run(["daily", "--skip-load", "--catch-up-days", "1"], builder)
    assert exit_code == EXIT_OK
    assert builder.built == [TUE]


def test_daily_warns_when_weekday_has_no_positions() -> None:
    _, _, err = _run(["daily", "--skip-load"], FakeBuilder([_built(MON)]))
    assert any("오늘 위치 기록이 DB 에 없다" in line for line in err)


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 10, 9, 10, 30, tzinfo=KST),  # 한글날(금)
        datetime(2026, 10, 12, 5, 20, tzinfo=KST),  # 평일이지만 수집 시작 전
    ],
)
def test_daily_does_not_warn_when_no_positions_are_expected(now: datetime) -> None:
    _, _, err = _run(["daily", "--skip-load"], FakeBuilder([_built(THU)]), now=now)
    assert err == []


def test_daily_with_date_runs_only_that_day_once() -> None:
    builder = FakeBuilder([_missing(THU), _missing(MON)], failures={MON: 1})
    stop = RecordingStop()
    exit_code, _, _ = _run(["daily", "--skip-load", "--date", "2026-10-12"], builder, stop=stop)
    assert exit_code == EXIT_LOAD_FAILED
    assert builder.built == []
    assert stop.waits == []


@pytest.mark.parametrize(
    "argv",
    [
        ["daily", "--catch-up-days", "-1"],
        ["daily", "--catch-up-days", "366"],
        ["daily", "--catch-up-days", "3", "--date", "2026-10-12"],
    ],
)
def test_invalid_catch_up_arguments_are_usage_errors(argv: list[str]) -> None:
    exit_code, _, _ = _run(argv, FakeBuilder([]))
    assert exit_code == EXIT_USAGE


# ---------------------------------------------------------------------------
# daily: 원본 적재
# ---------------------------------------------------------------------------
def _write_raw(data_dir: Path, day: date) -> None:
    folder = data_dir / day.isoformat()
    folder.mkdir(parents=True)
    path = folder / "raw_poll.jsonl"
    path.write_text("", encoding="utf-8")
    written_at = _at(day, 10, 15).timestamp()
    os.utime(path, (written_at, written_at))


def test_daily_loads_today_and_unfinished_days_with_raw_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for day in (THU, MON, TUE):
        _write_raw(tmp_path, day)
    builder = FakeBuilder([_built(THU), _missing(TUE)])  # MON 은 DB 에 위치 기록이 없다
    loaded: list[date] = []

    def fake_load(*, days: Sequence[date], **_: object) -> int:
        loaded.extend(days)
        for day in days:
            builder.statuses.setdefault(day, _missing(day))
        return EXIT_OK

    monkeypatch.setattr(catch_up, "cmd_load", fake_load)
    exit_code, _, _ = _run(["daily", "--data-dir", str(tmp_path)], builder)
    assert exit_code == EXIT_OK
    assert loaded == [MON, TUE]
    assert builder.built == [MON, TUE]


def test_daily_reloads_day_built_before_collection_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # MON 08:00 에 손으로 계산한 뒤 적재가 끊긴 날. DB 만 보면 완료로 보인다.
    _write_raw(tmp_path, MON)
    early = replace(_built(MON, computed_at=_at(MON, 8)), newest_position_at=_at(MON, 8))
    early = replace(early, newest_trip_end_at=_at(MON, 8))
    builder = FakeBuilder([early, _missing(TUE)])

    def fake_load(*, days: Sequence[date], **_: object) -> int:
        if days[0] == MON:
            builder.statuses[MON] = replace(early, newest_position_at=_at(MON, 10, 14))
        return EXIT_OK

    monkeypatch.setattr(catch_up, "cmd_load", fake_load)
    _run(["daily", "--data-dir", str(tmp_path)], builder)
    assert builder.built == [MON, TUE]


def test_failed_load_skips_build_of_that_day_and_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for day in (MON, TUE):
        _write_raw(tmp_path, day)
    builder = FakeBuilder([_missing(MON), _missing(TUE)])
    results = {MON: [EXIT_LOAD_FAILED, EXIT_OK], TUE: [EXIT_OK, EXIT_OK]}
    monkeypatch.setattr(catch_up, "cmd_load", lambda *, days, **_: results[days[0]].pop(0))

    exit_code, _, _ = _run(["daily", "--data-dir", str(tmp_path)], builder)
    assert exit_code == EXIT_OK
    # 1차: MON 은 일부만 들어갔을 수 있어 건너뛴다. 2차: MON 을 채우고 TUE 평가도 새로 계산한다.
    assert builder.built == [TUE, MON, TUE]


# ---------------------------------------------------------------------------
# 재시도
# ---------------------------------------------------------------------------
def test_daily_retries_only_unfinished_day() -> None:
    builder = FakeBuilder([_missing(MON), _missing(TUE)], failures={TUE: 2})
    stop = RecordingStop()
    exit_code, _, err = _run(["daily", "--skip-load"], builder, stop=stop)
    assert exit_code == EXIT_OK
    assert builder.built == [MON, TUE]
    assert stop.waits == list(RETRY_DELAYS_SEC[:2])
    assert not any("should-not-be-printed" in line for line in err)


def test_one_broken_day_does_not_block_the_others() -> None:
    builder = FakeBuilder([_missing(MON), _missing(TUE)], failures={MON: 99})
    exit_code, _, err = _run(["daily", "--skip-load"], builder)
    assert exit_code == EXIT_LOAD_FAILED
    assert builder.built == [TUE]  # 네 번 시도해도 성공한 날은 다시 계산하지 않는다
    assert any("재시도 뒤에도 실패" in line for line in err)


def test_status_query_failure_is_retried() -> None:
    class _FlakyBuilder(FakeBuilder):
        remaining = 1

        def fetch_day_statuses(self, since: date, until: date) -> list[DayStatus]:
            if self.remaining:
                self.remaining -= 1
                raise ConnectionError
            return super().fetch_day_statuses(since, until)

    builder = _FlakyBuilder([_missing(TUE)])
    exit_code, _, _ = _run(["daily", "--skip-load"], builder)
    assert exit_code == EXIT_OK
    assert builder.built == [TUE]


def test_config_error_is_not_retried() -> None:
    stop = RecordingStop()
    assert run_with_retry(lambda: EXIT_CONFIG_MISSING, stop=stop, err=print) == EXIT_CONFIG_MISSING
    assert stop.waits == []


def test_stop_signal_ends_retry_wait() -> None:
    calls: list[int] = []

    def attempt() -> int:
        calls.append(1)
        return EXIT_LOAD_FAILED

    assert run_with_retry(attempt, stop=RecordingStop(stop_after=1), err=print) == EXIT_LOAD_FAILED
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# daemon
# ---------------------------------------------------------------------------
def test_daemon_started_after_run_at_runs_immediately(tmp_path: Path) -> None:
    builder = FakeBuilder([_missing(TUE)])
    stop = RecordingStop(stop_after=1)  # 다음 실행을 기다리기 시작하면 종료
    argv = ["daemon", "--data-dir", str(tmp_path / "none")]
    exit_code, _, _ = _run(argv, builder, now=_at(TUE, 10, 41), stop=stop)
    assert exit_code == EXIT_OK
    assert builder.built == [TUE]


def test_daemon_started_before_run_at_waits_first(tmp_path: Path) -> None:
    builder = FakeBuilder([_missing(TUE)])
    stop = RecordingStop(stop_after=1)
    argv = ["daemon", "--data-dir", str(tmp_path / "none")]
    exit_code, _, _ = _run(argv, builder, now=_at(TUE, 5, 20), stop=stop)
    assert exit_code == EXIT_OK
    assert builder.built == []
    assert stop.waits == [(5 * 60 + 10) * 60.0]
