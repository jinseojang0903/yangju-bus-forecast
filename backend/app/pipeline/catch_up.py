"""일일 배치 실행: 오늘 적재, 빠진 날 보충, 실패 재시도.

날짜마다 따로 커밋한다. 한 날짜가 실패해도 나머지는 계속하고, 실패가 하나라도 있으면
0 이 아닌 종료 코드를 돌려준다. 이미 끝난 날은 앞 날짜가 새로 채워져 평가가 달라질 때만
다시 계산한다.
"""

import logging
import threading
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from app.collector.schedule import is_today_window_over, is_weekday, to_kst
from app.collector.storage import raw_poll_path
from app.core.holidays import is_service_holiday
from app.core.settings import KST
from app.loader.cli import (
    EXIT_CONFIG_MISSING,
    EXIT_LOAD_FAILED,
    EXIT_OK,
    cmd_load,
    describe_error,
)
from app.loader.rows import LoadTargets
from app.loader.store import LoaderStore
from app.pipeline.builder import PipelineSummary, PostgresPipelineBuilder
from app.pipeline.day_status import DayStatus

logger = logging.getLogger(__name__)

DEFAULT_CATCH_UP_DAYS = 30
# 실패 뒤 다시 시도하기까지의 대기(초). 수집 서버가 11:00 에 꺼지므로 10:30 실행의 재시도가
# 그 전에 끝나게 짧게 둔다. 그래도 실패하면 다음 평일 실행이 빠진 날로 보고 채운다.
RETRY_DELAYS_SEC: tuple[int, ...] = (60, 180, 300)

Printer = Callable[[str], None]
BuilderFactory = Callable[[], PostgresPipelineBuilder]
StoreFactory = Callable[[], LoaderStore]
SummaryFormatter = Callable[[PipelineSummary], list[str]]


def _is_raw_file_unloaded(path: Path, status: DayStatus | None) -> bool:
    """그날 계산을 마친 뒤에 원본 파일이 더 쓰였거나 아직 계산하지 않았으면 True.

    DB 만 보면 수집 도중에 적재·계산하고 끊긴 날이 완료로 보이므로 파일 수정 시각과 비교한다.
    """
    if not path.is_file():
        return False
    if status is None or status.needs_build or status.labeled_at is None:
        return True
    return datetime.fromtimestamp(path.stat().st_mtime, tz=KST) > status.labeled_at


def _load_days(
    *,
    today: date,
    window: Sequence[date],
    data_dir: Path,
    builder: PostgresPipelineBuilder,
    targets: LoadTargets,
    store_factory: StoreFactory,
    out: Printer,
    err: Printer,
) -> set[date]:
    """오늘과, 원본 파일에 적재하지 않은 줄이 있을 수 있는 날을 DB 에 넣는다. 실패한 날짜를 준다.

    실시간 동기화(app.loader watch)는 오늘 파일만 보므로, 지난 날의 남은 줄은 여기서만 들어간다.
    """
    statuses = {s.day: s for s in builder.fetch_day_statuses(window[0], window[-1])}
    days = [
        day
        for day in window
        if day == today or _is_raw_file_unloaded(raw_poll_path(data_dir, day), statuses.get(day))
    ]
    failed: set[date] = set()
    for day in days:
        load_rc = cmd_load(
            days=[day],
            data_dir=data_dir,
            include_trial=True,
            targets=targets,
            store_factory=store_factory,
            out=out,
            err=err,
        )
        if load_rc != EXIT_OK:
            failed.add(day)
    return failed


def _build_pending_days(
    statuses: Sequence[DayStatus],
    *,
    today: date,
    load_failed: set[date],
    skip_eval: bool,
    builder: PostgresPipelineBuilder,
    format_summary: SummaryFormatter,
    out: Printer,
    err: Printer,
) -> set[date]:
    """계산이 빠졌거나 평가가 오래된 날을 오래된 순으로 계산하고, 실패한 날짜를 돌려준다."""
    failed: set[date] = set()
    built_count = 0
    latest_labeled_at: datetime | None = None
    for status in sorted(statuses, key=lambda item: item.day):
        # 이번에 앞 날짜를 채웠으면 그 사례를 쓰는 뒤 날짜의 평가도 다시 계산한다. 실패한 날은
        # 사례가 바뀌지 않았으므로 뒤 날짜를 건드리지 않는다.
        needs_eval = not skip_eval and (
            (built_count > 0 and status.has_eval_targets) or status.needs_eval(latest_labeled_at)
        )
        if status.labeled_at is not None:
            latest_labeled_at = max(latest_labeled_at or status.labeled_at, status.labeled_at)
        if status.day in load_failed or not (status.needs_build or needs_eval):
            continue
        if status.day != today:
            out(f"[{status.day.isoformat()}] 지난 날짜를 다시 계산한다")
        try:
            summary = builder.build_days([status.day], include_eval=not skip_eval)
        except Exception as exc:  # 경계: 그날만 롤백됐다. 나머지 날짜는 계속한다
            err(f"[{status.day.isoformat()}] 파생 파이프라인 실패: {describe_error(exc)}")
            failed.add(status.day)
            continue
        built_count += 1
        for line in format_summary(summary):
            out(line)
    if not built_count and not failed and not load_failed:
        out(f"[{today.isoformat()}] 새로 계산할 날짜가 없다")
    return failed


def run_catch_up(
    *,
    now: datetime,
    data_dir: Path,
    catch_up_days: int,
    skip_load: bool,
    skip_eval: bool,
    store_factory: StoreFactory,
    builder_factory: BuilderFactory,
    format_summary: SummaryFormatter,
    out: Printer,
    err: Printer,
) -> int:
    """now 의 날짜(KST)부터 catch_up_days 일 전까지에서 계산이 빠진 날을 채운다(1회 시도).

    종료 코드: 0 모두 성공(할 일이 없을 때 포함), 2 설정 누락, 3 하나라도 실패.
    적재에 실패한 날은 DB 에 일부 줄만 있을 수 있어 계산하지 않고 다음 시도로 넘긴다.
    """
    today = to_kst(now).date()
    window = [today - timedelta(days=offset) for offset in range(catch_up_days, -1, -1)]
    load_failed: set[date] = set()
    try:
        builder = builder_factory()
        if not skip_load and data_dir.is_dir():
            try:
                targets = LoadTargets.from_settings()
            except ValueError as exc:
                err(f"설정 누락: {exc}")
                return EXIT_CONFIG_MISSING
            load_failed = _load_days(
                today=today,
                window=window,
                data_dir=data_dir,
                builder=builder,
                targets=targets,
                store_factory=store_factory,
                out=out,
                err=err,
            )
        statuses = builder.fetch_day_statuses(window[0], window[-1])
    except Exception as exc:  # 경계: DB 접속·조회 실패를 종료 코드로 바꿔 재시도하게 한다
        err(f"[{today.isoformat()}] 배치 준비 실패: {describe_error(exc)}")
        return EXIT_LOAD_FAILED

    is_collection_done = (
        is_weekday(today) and not is_service_holiday(today) and is_today_window_over(now)
    )
    if is_collection_done and all(status.day != today for status in statuses):
        err(f"[{today.isoformat()}] 오늘 위치 기록이 DB 에 없다. 수집기와 적재 상태를 확인한다")

    build_failed = _build_pending_days(
        statuses,
        today=today,
        load_failed=load_failed,
        skip_eval=skip_eval,
        builder=builder,
        format_summary=format_summary,
        out=out,
        err=err,
    )
    return EXIT_LOAD_FAILED if load_failed or build_failed else EXIT_OK


def run_with_retry(
    attempt: Callable[[], int],
    *,
    stop: threading.Event,
    err: Printer,
    delays_sec: Sequence[int] = RETRY_DELAYS_SEC,
) -> int:
    """attempt 가 실패(3)하면 delays_sec 만큼 기다렸다 다시 부른다. 마지막 종료 코드를 돌려준다.

    설정 누락(2)은 다시 해도 같으므로 재시도하지 않는다. 기다리는 중 stop 이 설정되면 그만둔다.
    """
    exit_code = attempt()
    for retry_no, delay_sec in enumerate(delays_sec, start=1):
        if exit_code != EXIT_LOAD_FAILED:
            return exit_code
        err(f"배치 실패. {delay_sec}초 뒤 다시 시도한다({retry_no}/{len(delays_sec)})")
        if stop.wait(delay_sec):
            return exit_code
        exit_code = attempt()
    if exit_code == EXIT_LOAD_FAILED:
        logger.error("pipeline_retries_exhausted attempts=%d", len(delays_sec) + 1)
        err("배치가 재시도 뒤에도 실패했다. 다음 실행이 빠진 날로 보고 다시 채운다")
    return exit_code
