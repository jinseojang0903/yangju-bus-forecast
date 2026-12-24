"""파생 테이블 자동 적재 파이프라인 CLI.

실행: cd backend && uv run python -m app.pipeline <명령>

    build   (--date YYYY-MM-DD | --from YYYY-MM-DD --to YYYY-MM-DD | --today) [--skip-eval]
            DB 의 bus_position 으로 trip → trip_label → segment_time → case_feature → eval_forecast
            테이블을 멱등(UPSERT) 계산·적재한다.

    daily   [--date YYYY-MM-DD] [--data-dir PATH] [--skip-load] [--skip-eval]
            평일 10:30 일배치용: JSONL 적재(`app.loader load`) 후 `pipeline build` 실행.

    daemon  [--run-at HH:MM] [--data-dir PATH] [--once]
            Docker/서버 상시 스케줄러: 평일 지정 시각(기본 10:30 KST)에 `daily` 자동 실행.
"""

import argparse
import io
import logging
import re
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, NoReturn

from app.collector.schedule import is_weekday, to_kst
from app.core.gbis_catalog import KST
from app.core.settings import Settings, get_settings
from app.loader.cli import (
    EXIT_CONFIG_MISSING,
    EXIT_LOAD_FAILED,
    EXIT_OK,
    EXIT_USAGE,
    MAX_RANGE_DAYS,
    cmd_load,
    describe_error,
)
from app.loader.rows import LoadTargets
from app.loader.store import LoaderStore, PostgresLoaderStore
from app.pipeline.builder import PipelineSummary, PostgresPipelineBuilder

logger = logging.getLogger(__name__)

DEFAULT_DAILY_RUN_AT = "10:30"
_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME_PATTERN = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")

Printer = Callable[[str], None]
BuilderFactory = Callable[[], PostgresPipelineBuilder]
StoreFactory = Callable[[], LoaderStore]


class _UsageError(Exception):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        raise _UsageError(message)


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def _parse_date(text: str) -> date:
    if not _DATE_PATTERN.fullmatch(text):
        raise argparse.ArgumentTypeError("형식은 YYYY-MM-DD 여야 한다")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("없는 날짜다") from exc


def parse_run_at(text: str) -> time:
    match = _TIME_PATTERN.fullmatch(text.strip())
    if match is None:
        raise argparse.ArgumentTypeError("시각 형식은 HH:MM(00:00~23:59) 이어야 한다")
    return time(int(match.group(1)), int(match.group(2)))


def next_weekday_run_at(now: datetime, run_at: time) -> datetime:
    """다음 평일 run_at 시각(KST). 오늘이 평일이고 아직 run_at 전이면 오늘을 돌려준다."""
    local = to_kst(now)
    candidate_date = local.date()
    candidate = datetime.combine(candidate_date, run_at, tzinfo=KST)
    if is_weekday(candidate_date) and candidate > local:
        return candidate
    candidate_date += timedelta(days=1)
    while not is_weekday(candidate_date):
        candidate_date += timedelta(days=1)
    return datetime.combine(candidate_date, run_at, tzinfo=KST)


def _print_err(message: str) -> None:
    print(message, file=sys.stderr)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def format_summary(summary: PipelineSummary) -> list[str]:
    lines: list[str] = []
    for item in summary.days:
        lines.append(
            f"[{item.day.isoformat()}] trip={item.trips_upserted},"
            f" label={item.labels_upserted},"
            f" segment={item.segments_upserted},"
            f" feature={item.features_upserted},"
            f" eval={item.evals_upserted}"
        )
    if len(summary.days) > 1:
        lines.append(
            f"== 합계 {len(summary.days)}일 =="
            f" trip={summary.trips_total}, label={summary.labels_total},"
            f" segment={summary.segments_total}, feature={summary.features_total},"
            f" eval={summary.evals_total}"
        )
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="python -m app.pipeline",
        description=(
            "수집 데이터로 파생 테이블"
            "(trip·trip_label·segment_time·case_feature·eval_forecast) 적재"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_ArgumentParser)

    build = sub.add_parser("build", help="지정 날짜의 파생 테이블 계산·적재")
    group = build.add_mutually_exclusive_group(required=True)
    group.add_argument("--date", type=_parse_date, metavar="YYYY-MM-DD")
    group.add_argument("--from", dest="date_from", type=_parse_date, metavar="YYYY-MM-DD")
    group.add_argument("--today", action="store_true", help="오늘(KST) 날짜 처리")
    build.add_argument("--to", dest="date_to", type=_parse_date, metavar="YYYY-MM-DD")
    build.add_argument("--skip-eval", action="store_true", help="eval_forecast 계산을 건너뛴다")

    daily = sub.add_parser("daily", help="JSONL 최종 적재 후 파생 테이블 계산·적재")
    daily.add_argument("--date", type=_parse_date, metavar="YYYY-MM-DD", help="기본: 오늘(KST)")
    daily.add_argument("--data-dir", type=Path, metavar="PATH", help="수집 데이터 폴더")
    daily.add_argument("--skip-load", action="store_true", help="JSONL 적재 단계를 건너뛴다")
    daily.add_argument("--skip-eval", action="store_true", help="eval_forecast 계산을 건너뛴다")

    daemon = sub.add_parser("daemon", help="평일 지정 시각(KST)에 daily 파이프라인을 자동 실행")
    daemon.add_argument(
        "--run-at",
        type=parse_run_at,
        default=parse_run_at(DEFAULT_DAILY_RUN_AT),
        metavar="HH:MM",
        help=f"실행 시각(KST, 기본 {DEFAULT_DAILY_RUN_AT})",
    )
    daemon.add_argument("--data-dir", type=Path, metavar="PATH", help="수집 데이터 폴더")
    daemon.add_argument("--once", action="store_true", help="지금 1회 daily 실행 후 종료")
    return parser


def _resolve_build_days(args: argparse.Namespace, today: date) -> list[date]:
    if args.today:
        if args.date_to is not None:
            raise _UsageError("--to 는 --from 과 함께 쓴다")
        return [today]
    if args.date is not None:
        if args.date_to is not None:
            raise _UsageError("--to 는 --from 과 함께 쓴다")
        return [args.date]
    if args.date_to is None:
        raise _UsageError("--from 에는 --to 가 필요하다")
    if args.date_to < args.date_from:
        raise _UsageError("--to 가 --from 보다 앞이다")
    if (args.date_to - args.date_from).days + 1 > MAX_RANGE_DAYS:
        raise _UsageError(f"기간은 {MAX_RANGE_DAYS}일 이하여야 한다")
    return _days(args.date_from, args.date_to)


def _run_daily_for_day(
    *,
    day: date,
    data_dir: Path,
    skip_load: bool,
    skip_eval: bool,
    store_factory: StoreFactory,
    builder_factory: BuilderFactory,
    out: Printer,
    err: Printer,
) -> int:
    if not skip_load and data_dir.is_dir():
        try:
            targets = LoadTargets.from_settings()
        except ValueError as exc:
            err(f"설정 누락: {exc}")
            return EXIT_CONFIG_MISSING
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
            return load_rc

    try:
        builder = builder_factory()
        summary = builder.build_days([day], include_eval=not skip_eval)
    except Exception as exc:
        err(f"[{day.isoformat()}] 파생 파이프라인 실패: {describe_error(exc)}")
        return EXIT_LOAD_FAILED
    for line in format_summary(summary):
        out(line)
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    store_factory: StoreFactory | None = None,
    builder_factory: BuilderFactory | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(KST),
    stop_event: threading.Event | None = None,
    out: Printer = print,
    err: Printer = _print_err,
) -> int:
    _configure_stdout()
    now = to_kst(clock())
    try:
        args = build_parser().parse_args(argv)
        build_days = _resolve_build_days(args, now.date()) if args.command == "build" else []
    except _UsageError as exc:
        err(f"사용법 오류: {exc}")
        return EXIT_USAGE

    resolved = settings if settings is not None else get_settings()
    if store_factory is None or builder_factory is None:
        if not resolved.has_database_url:
            err("DATABASE_URL 이 설정되지 않았다")
            return EXIT_CONFIG_MISSING
        sslrootcert = resolved.database_sslrootcert_path
        if sslrootcert is not None and not sslrootcert.is_file():
            err(f"DATABASE_SSLROOTCERT 파일이 없다: {sslrootcert}")
            return EXIT_CONFIG_MISSING
        db_url = resolved.database_url.get_secret_value().strip()
        cert_str = str(sslrootcert) if sslrootcert is not None else None
        if store_factory is None:

            def _default_store() -> LoaderStore:
                return PostgresLoaderStore.connect(db_url, sslrootcert=cert_str)

            store_factory = _default_store
        if builder_factory is None:

            def _default_builder() -> PostgresPipelineBuilder:
                return PostgresPipelineBuilder(db_url, sslrootcert=cert_str)

            builder_factory = _default_builder

    if args.command == "build":
        try:
            summary = builder_factory().build_days(build_days, include_eval=not args.skip_eval)
        except Exception as exc:
            err(f"파생 파이프라인 실패: {describe_error(exc)}")
            return EXIT_LOAD_FAILED
        for line in format_summary(summary):
            out(line)
        return EXIT_OK

    data_dir: Path = args.data_dir if args.data_dir is not None else resolved.data_dir
    if args.command == "daily":
        target_day = args.date if args.date is not None else now.date()
        return _run_daily_for_day(
            day=target_day,
            data_dir=data_dir,
            skip_load=args.skip_load,
            skip_eval=args.skip_eval,
            store_factory=store_factory,
            builder_factory=builder_factory,
            out=out,
            err=err,
        )

    if args.command == "daemon":
        if args.once:
            return _run_daily_for_day(
                day=now.date(),
                data_dir=data_dir,
                skip_load=False,
                skip_eval=False,
                store_factory=store_factory,
                builder_factory=builder_factory,
                out=out,
                err=err,
            )

        stop = stop_event or threading.Event()

        def _handle_signal(_signum: int, _frame: Any) -> None:
            stop.set()

        prev_sigint = None
        prev_sigterm = None
        if threading.current_thread() is threading.main_thread():
            prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
            if hasattr(signal, "SIGTERM"):
                prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

        try:
            while not stop.is_set():
                current = to_kst(clock())
                next_at = next_weekday_run_at(current, args.run_at)
                wait_sec = max(1.0, (next_at - current).total_seconds())
                logger.info("pipeline_daemon_waiting next_run_at=%s", next_at.isoformat())
                out(f"다음 일일 파이프라인 대기: {next_at.isoformat()}")
                if stop.wait(wait_sec):
                    break
                run_day = to_kst(clock()).date()
                _run_daily_for_day(
                    day=run_day,
                    data_dir=data_dir,
                    skip_load=False,
                    skip_eval=False,
                    store_factory=store_factory,
                    builder_factory=builder_factory,
                    out=out,
                    err=err,
                )
            return EXIT_OK
        finally:
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_sigterm)

    raise AssertionError(f"알 수 없는 명령: {args.command}")
