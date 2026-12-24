"""수집 JSONL → PostgreSQL 준실시간 증분 동기화 워커(`app.loader watch`).

수집기(`app.collector run`)는 장애 격리를 위해 JSONL 파일에만 쓰고 DB 를 직접 부르지 않는다.
이 워커는 별도 프로세스(또는 컨테이너)로 돌면서 `raw_poll.jsonl` 에 새로 추가된 줄을 주기적으로
증분 적재해, 출근 시간(05:30~10:15 KST) 중에도 API 서버(Vercel 등)가 DB 에서 최신 실시간
위치·도착 데이터를 바로 읽을 수 있게 한다.

특징:
- 파일 오프셋·줄 번호를 추적해 새로 추가된 줄만 읽고, 새 줄이 없으면 DB 를 호출하지 않는다.
- 멱등 키(`raw_poll(jsonl_file, line_no)`) 덕분에 재시작 시 처음부터 다시 읽어도 중복이 없다.
- 기준정보(`reference/<날짜>`)가 새로 생기면 `route`·`station`·`route_station` 을 업서트한다.
- DB 장애 시 안전 오류 코드만 남기고 다음 주기에 재연결한다(수집기 프로세스에 영향을 주지 않음).
"""

import logging
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.gbis_catalog import KST
from app.loader.jsonl import read_day_incremental
from app.loader.load import DayLoadResult, ReferenceLoadResult, write_day, write_reference
from app.loader.reference import find_reference_dir, read_reference
from app.loader.rows import LoadTargets
from app.loader.store import LoaderStore

logger = logging.getLogger(__name__)

DEFAULT_WATCH_INTERVAL_SEC = 15
MIN_WATCH_INTERVAL_SEC = 5
MAX_WATCH_INTERVAL_SEC = 300


@dataclass
class _FileCursor:
    offset: int = 0
    line_no: int = 1


@dataclass(frozen=True)
class SyncTickSummary:
    """한 주기 동기화 요약."""

    day: date
    reference_synced: bool
    reference_result: ReferenceLoadResult | None
    day_results: dict[date, DayLoadResult]
    lines_written: int
    positions_inserted: int
    arrivals_inserted: int
    error: str | None = None


def _safe_error_label(exc: BaseException) -> str:
    parts = [type(exc).__name__]
    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(sqlstate, str) and sqlstate:
        parts.append(f"sqlstate={sqlstate}")
    return " ".join(parts)


class RealtimeDbSyncer:
    """수집 폴더를 감시하며 새 JSONL 줄과 기준정보를 PostgreSQL 에 증분 적재한다."""

    def __init__(
        self,
        *,
        data_dir: Path,
        targets: LoadTargets,
        store_factory: Callable[[], LoaderStore],
        include_trial: bool = True,
        sync_reference: bool = True,
        clock: Callable[[], datetime] = lambda: datetime.now(KST),
    ) -> None:
        self._data_dir = data_dir
        self._targets = targets
        self._store_factory = store_factory
        self._include_trial = include_trial
        self._sync_reference = sync_reference
        self._clock = clock
        self._store: LoaderStore | None = None
        self._cursors: dict[date, _FileCursor] = {}
        self._last_reference_sig: tuple[str, tuple[tuple[str, int, int], ...]] | None = None

    def close(self) -> None:
        if self._store is not None:
            try:
                self._store.close()
            except Exception:  # 종료 시 정리 실패는 무시
                pass
            self._store = None

    def _ensure_store(self) -> LoaderStore:
        if self._store is None:
            self._store = self._store_factory()
        return self._store

    def _reset_store(self) -> None:
        self.close()

    def _reference_signature(self, folder: Path) -> tuple[str, tuple[tuple[str, int, int], ...]]:
        entries = []
        for path in sorted(folder.iterdir()):
            if path.is_file():
                st = path.stat()
                entries.append((path.name, st.st_size, st.st_mtime_ns))
        return (folder.name, tuple(entries))

    def _maybe_sync_reference(self, store: LoaderStore) -> tuple[bool, ReferenceLoadResult | None]:
        if not self._sync_reference:
            return False, None
        folder = find_reference_dir(self._data_dir, None)
        if folder is None:
            return False, None
        sig = self._reference_signature(folder)
        if sig == self._last_reference_sig:
            return False, None
        batch = read_reference(folder, date.fromisoformat(folder.name))
        result = write_reference(store, batch)
        self._last_reference_sig = sig
        logger.info(
            "loader_watch_reference_synced folder=%s routes=%d stations=%d route_stations=%d",
            folder.name,
            result.routes,
            result.stations,
            result.route_stations,
        )
        return True, result

    def _candidate_days(self, today: date) -> list[date]:
        """오늘과(자정 직후 잔여 줄 처리용) 어제 날짜를 확인한다."""
        yesterday = today - timedelta(days=1)
        days: list[date] = []
        if yesterday in self._cursors:
            days.append(yesterday)
        days.append(today)
        # 이틀 이전 커서는 메모리에서 정리한다.
        for stale_day in [d for d in self._cursors if d < yesterday]:
            del self._cursors[stale_day]
        return days

    def sync_once(self) -> SyncTickSummary:
        """기준정보 변경분과 오늘(및 자정 직후 어제) 새 JSONL 줄을 DB 에 반영한다."""
        today = self._clock().astimezone(KST).date()
        day_results: dict[date, DayLoadResult] = {}
        reference_synced = False
        reference_result: ReferenceLoadResult | None = None
        total_lines = 0
        total_positions = 0
        total_arrivals = 0

        try:
            store = self._ensure_store()
            reference_synced, reference_result = self._maybe_sync_reference(store)

            for day in self._candidate_days(today):
                cursor = self._cursors.get(day, _FileCursor())
                inc = read_day_incremental(
                    self._data_dir,
                    day,
                    start_offset=cursor.offset,
                    start_line_no=cursor.line_no,
                    include_trial=self._include_trial,
                    targets=self._targets,
                )
                if not inc.batch.stats.file_exists:
                    continue
                if not inc.batch.lines:
                    # 대상 줄이 없더라도 파일 끝까지 읽은 오프셋은 전진한다(다른 노선 줄 건너뛰기).
                    self._cursors[day] = _FileCursor(inc.next_offset, inc.next_line_no)
                    continue
                result = write_day(store, inc.batch)
                # DB 커밋이 끝난 뒤에만 커서를 전진해 실패 시 같은 줄을 재시도한다.
                self._cursors[day] = _FileCursor(inc.next_offset, inc.next_line_no)
                day_results[day] = result
                total_lines += result.raw_poll_inserted
                total_positions += result.positions_inserted
                total_arrivals += result.arrivals_inserted
                if (
                    result.raw_poll_inserted
                    or result.positions_inserted
                    or result.arrivals_inserted
                ):
                    logger.info(
                        "loader_watch_day_synced day=%s raw_poll_new=%d"
                        " positions_new=%d arrivals_new=%d",
                        day.isoformat(),
                        result.raw_poll_inserted,
                        result.positions_inserted,
                        result.arrivals_inserted,
                    )
        except Exception as exc:  # 경계: DB 장애·네트워크 끊김 시 재연결 준비 후 다음 주기 재시도
            label = _safe_error_label(exc)
            logger.warning("loader_watch_tick_failed error=%s", label)
            self._reset_store()
            return SyncTickSummary(
                day=today,
                reference_synced=reference_synced,
                reference_result=reference_result,
                day_results=day_results,
                lines_written=total_lines,
                positions_inserted=total_positions,
                arrivals_inserted=total_arrivals,
                error=label,
            )

        return SyncTickSummary(
            day=today,
            reference_synced=reference_synced,
            reference_result=reference_result,
            day_results=day_results,
            lines_written=total_lines,
            positions_inserted=total_positions,
            arrivals_inserted=total_arrivals,
        )


def run_watch_loop(
    syncer: RealtimeDbSyncer,
    *,
    interval_sec: int = DEFAULT_WATCH_INTERVAL_SEC,
    once: bool = False,
    stop_event: threading.Event | None = None,
    on_tick: Callable[[SyncTickSummary], None] | None = None,
) -> int:
    """증분 동기화 루프. once=True 면 1회 실행 후 종료(실패 시 3, 성공 시 0)."""
    stop = stop_event or threading.Event()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        stop.set()

    prev_sigint = None
    prev_sigterm = None
    if threading.current_thread() is threading.main_thread() and not once:
        prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

    try:
        while not stop.is_set():
            summary = syncer.sync_once()
            if on_tick is not None:
                on_tick(summary)
            if once:
                return 3 if summary.error else 0
            stop.wait(interval_sec)
        return 0
    finally:
        syncer.close()
        if prev_sigint is not None:
            signal.signal(signal.SIGINT, prev_sigint)
        if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_sigterm)
