"""대상별 독립 작업자로 도는 수집기.

대상(위치 v2 × 노선, 도착 v2 × 정류장)마다 작업자 스레드가 하나씩 있다(settings.COLLECT_TARGET).
- 각 작업자는 자기 주기의 KST 자정 기준 경계에서 호출하고, 다른 작업자를 기다리지 않는다.
- 늦게 깨어남 허용(TICK_GRACE_SEC)과 늦은 주기 건너뛰기는 작업자마다 따로 적용하고,
  건너뛴 주기 수를 대상별로 센다(상태 파일 targets, 로그 WARNING cycles_skipped).
- HTTP 클라이언트는 대상마다 따로 둔다(httpx.Client 를 스레드 간에 공유하지 않는다).
  타임아웃은 그 대상의 주기보다 짧다(settings.call_timeout_sec: 10초 주기 → 8초).
- 수집기는 JSONL 원본 파일과 status.json 만 쓴다(DB 적재는 분리된 배치 `app.loader` 담당).
  JSONL 쓰기·status.json 갱신은 잠금으로 직렬화하고, 상태 파일은 묶어 쓰기를 해
  잠금 대기로 G1300 이 밀리지 않게 한다.
- 호출 수는 호출 전에 저장한다. API 별 안전 상한에 닿으면 그 API 의 모든 작업자가
  그날 호출을 멈춘다.
수집에 실패한 시간의 데이터는 다시 얻을 수 없으므로, 어떤 예외도 작업자를 멈추지 않게 하고 기록한다.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from app.collector.gbis import CallResult, GbisClient
from app.collector.planner import (
    Job,
    PlannedCall,
    PollOutcome,
    ThreadRunner,
    WorkerRunner,
    base_interval,
    missing_target_ids,
    plan_calls,
    plan_problems,
)
from app.collector.redact import Redactor, describe_exception
from app.collector.schedule import (
    Clock,
    is_in_window,
    is_on_boundary,
    is_today_window_over,
    next_tick,
    next_window_start,
    to_kst,
)
from app.collector.status import StatusStore, status_path
from app.collector.storage import append_jsonl, build_record, raw_poll_path
from app.collector.watchdog import WorkerWatchdog
from app.core.config import MODE_ONCE as MODE_ONCE
from app.core.config import MODE_RUN as MODE_RUN
from app.core.config import MODE_TRIAL as MODE_TRIAL
from app.core.gbis_catalog import (
    CALL_LIMITS,
    COLLECT_TARGET,
    QUOTA_THROTTLE_AFTER_CONSECUTIVE,
    QUOTA_THROTTLE_PROBE_INTERVAL_SEC,
    CallLimits,
    CollectTarget,
    call_timeout_sec,
    planned_daily_calls,
)

__all__ = [
    "HEARTBEAT_EVERY_SEC",
    "LOCK_WAIT_WARN_SEC",
    "MODE_ONCE",
    "MODE_RUN",
    "MODE_TRIAL",
    "QUOTA_EXCEEDED_LOG_EVERY",
    "WORKER_CRASH_BACKOFF_SEC",
    "ClientFactory",
    "Collector",
    "Job",
    "PlannedCall",
    "PollOutcome",
    "ThreadRunner",
    "WorkerRunner",
    "base_interval",
    "missing_target_ids",
    "plan_calls",
    "plan_problems",
]

logger = logging.getLogger(__name__)

# 이 시간(초)마다 INFO 로 누적 호출 수를 남긴다.
HEARTBEAT_EVERY_SEC = 1800
# 상태 파일·JSONL 잠금을 이보다 오래 기다리면 WARNING(G1300 이 밀리는지 보려고).
LOCK_WAIT_WARN_SEC = 0.5
# 작업자 안에서 주기를 넘기기 전에 예외가 나면 이만큼 쉬고 다시 시도한다(빈 회전 방지).
WORKER_CRASH_BACKOFF_SEC = 1.0
# 포털 호출량 초과가 이어지면 이 횟수마다 다시 ERROR 로 남긴다(첫 번째는 항상).
QUOTA_EXCEEDED_LOG_EVERY = 100

# 대상 주기에 맞춘 타임아웃(초)을 받아 그 대상 전용 클라이언트를 만든다.
ClientFactory = Callable[[float], GbisClient]


@dataclass
class _WindowLog:
    """창 진입·종료·창 밖 대기 로그를 작업자 수만큼 반복하지 않으려고 둔다."""

    entered_day: date | None = None
    closed_day: date | None = None
    announced_next_start: datetime | None = None
    last_heartbeat: datetime | None = None
    in_window_keys: set[str] = field(default_factory=set)  # 지금 창 안에서 도는 작업자


class Collector:
    def __init__(
        self,
        *,
        data_dir: Path,
        client_factory: ClientFactory,
        clock: Clock,
        redactor: Redactor,
        mode: str,
        target: CollectTarget = COLLECT_TARGET,
        limits: CallLimits = CALL_LIMITS,
        sleep: Callable[[float], object] | None = None,
        max_sleep_chunk_sec: float = 1.0,
        interval_sec: int | None = None,
        runner: WorkerRunner | None = None,
    ) -> None:
        """interval_sec 가 None 이면 대상별 주기(settings)를 쓴다(정식 수집).

        값이 있으면 모든 대상을 그 간격으로 부른다(시운전 --interval-sec 전용).
        client_factory 는 대상마다 한 번 불려 그 대상 전용 클라이언트를 만든다.
        sleep 은 작업자 스레드 안에서 불린다(기본: stop 이벤트 대기라 SIGTERM 에 바로 깬다).
        """
        self.data_dir = data_dir
        self.interval_override = interval_sec
        self.planned_calls = plan_calls(target, interval_sec)
        self.interval_sec = base_interval(self.planned_calls)
        self.planned_daily = planned_daily_calls(target) if interval_sec is None else None
        self._intervals = {p.key: p.interval_sec for p in self.planned_calls}
        self.clock = clock
        self.redactor = redactor
        self.mode = mode
        self.target = target
        self._client_factory = client_factory
        self._clients: dict[str, GbisClient] = {}
        self._clients_lock = threading.Lock()
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self._max_sleep_chunk_sec = max_sleep_chunk_sec
        self._runner = runner or ThreadRunner()
        # 상태(메모리) 변경은 _status_lock, 상태 파일 쓰기는 _save_lock, JSONL 은 _jsonl_lock.
        # 잠금을 쥔 채 호출·잠자기를 하지 않는다.
        self._status_lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._jsonl_lock = threading.Lock()
        self._status_version = 0  # 메모리 상태가 저장을 요청한 횟수
        self._saved_version = 0  # 파일에 반영된 마지막 요청 번호
        self._window_log = _WindowLog()
        self._watchdog = WorkerWatchdog(self._status_lock)
        self.status = StatusStore(
            status_path(data_dir),
            redactor,
            limits,
            today=to_kst(clock.now()).date(),
            mode=mode,
            db_enabled=False,
        )

    # -- 종료 -------------------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()

    @property
    def is_stopping(self) -> bool:
        return self._stop.is_set()

    def close(self) -> None:
        """대상별 HTTP 클라이언트를 닫는다. 작업자가 모두 끝난 뒤 부른다."""
        with self._clients_lock:
            clients = list(self._clients.values())
            self._clients.clear()
        for client in clients:
            try:
                client.close()
            except Exception as exc:
                logger.warning(
                    "client_close_failed error=%s", describe_exception(exc, self.redactor)
                )

    def _client_for(self, planned: PlannedCall) -> GbisClient:
        with self._clients_lock:
            client = self._clients.get(planned.key)
            if client is None:
                client = self._client_factory(call_timeout_sec(planned.interval_sec))
                self._clients[planned.key] = client
            return client

    # -- 1회(once) ----------------------------------------------------------------
    def due_calls(self, tick: datetime | None) -> list[PlannedCall]:
        """tick 이 자기 주기의 경계인 대상. tick 이 None 이면(once) 전부."""
        if tick is None:
            return list(self.planned_calls)
        return [p for p in self.planned_calls if is_on_boundary(tick, p.interval_sec)]

    def poll_cycle(self, tick: datetime | None = None) -> list[PollOutcome]:
        """due_calls(tick) 을 이 스레드에서 차례로 호출한다(once 와 테스트용)."""
        outcomes: list[PollOutcome] = []
        for planned in self.due_calls(tick):
            if self.is_stopping:
                break
            outcomes.append(self.poll_target(planned))
        return outcomes

    # -- 대상 1건 호출 -------------------------------------------------------------
    def poll_target(self, planned: PlannedCall) -> PollOutcome:
        """한 대상을 1회 호출한다: 카운트 저장 → 호출 → JSONL → 상태 파일."""
        service = planned.endpoint.service
        collected_at = to_kst(self.clock.now())
        first_cap = False
        calls = limit = 0
        with self._status_lock:
            self._watchdog.record_attempt(planned.key, collected_at)
            self._prepare_status(collected_at)
            is_allowed = self.status.can_call(service)
            is_throttle_skip = False
            if is_allowed and not self.status.take_probe(
                service, collected_at, QUOTA_THROTTLE_PROBE_INTERVAL_SEC
            ):
                is_allowed, is_throttle_skip = False, True
                self.status.add_target_throttle_skip(planned.key, planned.interval_sec)
            if is_allowed:
                self.status.begin_call(service, collected_at)
                self.status.begin_target_call(planned.key, planned.interval_sec, collected_at)
            elif not is_throttle_skip:
                first_cap = self.status.mark_capped(service, collected_at)
                self.status.add_target_cap_skip(planned.key, planned.interval_sec)
                calls, limit = self.status.calls(service), self.status.limit_for(service)

        if is_throttle_skip:
            return PollOutcome(planned, collected_at, None, None, skipped_reason="throttled")
        if not is_allowed:
            if first_cap:
                logger.error(
                    "call_cap_reached service=%s calls=%d limit=%d "
                    "action=stop_all_workers_of_this_api_until_tomorrow",
                    service,
                    calls,
                    limit,
                )
                self._persist_status()
            return PollOutcome(planned, collected_at, None, None, skipped_reason="daily_cap")

        # 호출 전에 카운트를 저장한다. 호출 도중 죽어도 하루 호출 수가 적게 남지 않는다.
        self._persist_status()
        try:
            result = self._client_for(planned).call(planned.endpoint, planned.params)
        except Exception as exc:
            message = describe_exception(exc, self.redactor)
            logger.error("poll_crashed api=%s target=%s error=%s", service, planned.label, message)
            self._finish_call(planned, ok=False, error=message, at=collected_at)
            return PollOutcome(planned, collected_at, None, None, skipped_reason="exception")

        if result.is_quota_exceeded:
            self._report_quota_exceeded(planned, result, collected_at)

        try:
            record = build_record(
                collected_at=collected_at,
                result=result,
                mode=self.mode,
                interval_sec=planned.interval_sec,
            )
        except Exception as exc:
            message = describe_exception(exc, self.redactor)
            logger.error(
                "record_build_failed api=%s target=%s error=%s", service, planned.label, message
            )
            self._finish_call(planned, ok=False, error=message, at=collected_at, result=result)
            return PollOutcome(planned, collected_at, result, None, skipped_reason="record_error")

        jsonl_path = self._append_jsonl(record, collected_at)
        self._finish_call(planned, ok=result.ok, error=result.error, at=collected_at, result=result)
        self._log_result(planned, result)
        return PollOutcome(planned, collected_at, result, jsonl_path)

    def _prepare_status(self, now: datetime) -> None:
        """_status_lock 안에서 부른다. 날짜가 바뀌었으면 새로 세고, 창·계획을 적는다."""
        self.status.roll_to(now.date())
        self.status.set_in_window(is_in_window(now))
        self.status.set_plan(
            interval_sec=self.interval_sec,
            intervals=dict(self._intervals),
            planned_daily_calls=self.planned_daily,
        )

    def _finish_call(
        self,
        planned: PlannedCall,
        *,
        ok: bool,
        error: str | None,
        at: datetime,
        result: CallResult | None = None,
    ) -> None:
        """호출 결과를 상태에 반영하고 저장한다. result 가 있으면 호출량 초과 감속도 갱신한다."""
        service = planned.endpoint.service
        throttle_change: str | None = None
        with self._status_lock:
            self.status.end_call(service, ok=ok, error=error, at=at)
            self.status.end_target_call(
                planned.key,
                planned.interval_sec,
                ok=ok,
                at=at,
                is_empty=result is not None and result.is_empty,
            )
            if result is not None:
                throttle_change = self.status.record_quota_outcome(
                    service,
                    is_quota_exceeded=result.is_quota_exceeded,
                    ok=result.ok,
                    at=at,
                    throttle_after=QUOTA_THROTTLE_AFTER_CONSECUTIVE,
                    probe_interval_sec=QUOTA_THROTTLE_PROBE_INTERVAL_SEC,
                )
        if throttle_change == "started":
            logger.error(
                "quota_throttle_started service=%s consecutive_quota_exceeded=%d "
                "probe_every_sec=%d action=probe_only_until_normal_response",
                service,
                QUOTA_THROTTLE_AFTER_CONSECUTIVE,
                QUOTA_THROTTLE_PROBE_INTERVAL_SEC,
            )
        elif throttle_change == "ended":
            logger.info(
                "quota_throttle_ended service=%s target=%s action=back_to_normal_intervals",
                service,
                planned.label,
            )
        self._persist_status()

    def _append_jsonl(self, record: dict[str, Any], at: datetime) -> Path | None:
        """한 파일에 줄마다 flush+fsync. 디스크·직렬화 오류는 상태 파일에 남기고 계속한다."""
        target_path = raw_poll_path(self.data_dir, at.date())
        waiting_since = time.monotonic()
        try:
            with self._jsonl_lock:
                self._warn_if_slow_lock("jsonl", waiting_since)
                append_jsonl(target_path, record, self.redactor)
            return target_path
        except Exception as exc:
            message = describe_exception(exc, self.redactor)
            logger.error("jsonl_write_failed path=%s error=%s", target_path, message)
            with self._status_lock:
                self.status.record_jsonl_failure(message, at)
            return None

    def _report_quota_exceeded(
        self, planned: PlannedCall, result: CallResult, at: datetime
    ) -> None:
        service = planned.endpoint.service
        with self._status_lock:
            is_first = self.status.record_quota_exceeded(service, at)
            count = int(self.status.api(service)["quota_exceeded"])
        if is_first:
            logger.error(
                "GBIS_DAILY_QUOTA_EXCEEDED service=%s api=%s target=%s at=%s error=%s "
                "action=check_portal_quota_and_other_processes_using_this_key",
                service,
                result.api,
                planned.label,
                at.isoformat(),
                result.error,
            )
        elif count % QUOTA_EXCEEDED_LOG_EVERY == 0:
            logger.error("gbis_daily_quota_exceeded_continues service=%s count=%d", service, count)

    def _persist_status(self) -> None:
        """상태 파일 저장(묶어 쓰기).

        요청 번호를 받고 쓰기 잠금을 얻는다. 기다리는 동안 다른 작업자가 이 요청 이후의 내용까지
        이미 썼으면 쓰지 않는다. 그래서 같은 순간에 여러 작업자가 요청해도 파일 쓰기는 한두 번이다.
        """
        with self._status_lock:
            self._status_version += 1
            wanted = self._status_version
        waiting_since = time.monotonic()
        with self._save_lock:
            self._warn_if_slow_lock("status", waiting_since)
            if self._saved_version >= wanted:
                return
            with self._status_lock:
                version = self._status_version
                snapshot = self.status.snapshot(to_kst(self.clock.now()))
            try:
                self.status.write(snapshot)
            except Exception as exc:
                logger.error("status_write_failed error=%s", describe_exception(exc, self.redactor))
                return
            self._saved_version = version

    def _warn_if_slow_lock(self, name: str, waiting_since: float) -> None:
        waited = time.monotonic() - waiting_since
        if waited >= LOCK_WAIT_WARN_SEC:
            logger.warning(
                "lock_wait_slow lock=%s wait_ms=%d thread=%s",
                name,
                int(waited * 1000),
                threading.current_thread().name,
            )

    def _log_result(self, planned: PlannedCall, result: CallResult) -> None:
        with self._status_lock:
            counters = dict(self.status.api(result.service))
        if result.ok:
            logger.debug(
                "poll api=%s target=%s ok=true http=%s code=%s items=%d ms=%d calls=%d",
                result.api,
                planned.label,
                result.http_status,
                result.result_code,
                len(result.items),
                result.elapsed_ms,
                counters["calls"],
            )
        else:
            logger.warning(
                "poll_failed api=%s target=%s http=%s code=%s error=%s ms=%d "
                "consecutive_failures=%d calls=%d",
                result.api,
                planned.label,
                result.http_status,
                result.result_code,
                result.error,
                result.elapsed_ms,
                counters["consecutive_failures"],
                counters["calls"],
            )

    # -- 오래 도는 작업자 ----------------------------------------------------------
    def sleep_until(self, target: datetime) -> None:
        """target 까지 잔다. 시계를 매번 다시 읽어 절전·시계 변경에도 늦게 깨지 않게 한다."""
        while not self.is_stopping:
            remaining = (target - self.clock.now()).total_seconds()
            if remaining <= 0:
                return
            self._sleep(min(remaining, self._max_sleep_chunk_sec))

    def run(self, *, exit_after_window: bool = False) -> None:
        """대상마다 작업자를 띄워 수집 창 안에서 자기 주기 경계마다 호출한다."""
        logger.info(
            "collector_started mode=%s exit_after_window=%s workers=%d targets=%s data_dir=%s",
            self.mode,
            exit_after_window,
            len(self.planned_calls),
            self._describe_targets(),
            self.data_dir,
        )
        self._run_workers(until=None, exit_after_window=exit_after_window)
        self._finish_run("collector_stopped")

    def run_trial(self, until: datetime) -> None:
        """시운전: 수집 창·요일을 무시하고 until 미만의 자기 주기 경계마다 호출한 뒤 돌아온다."""
        until = to_kst(until)
        logger.info(
            "trial_started mode=%s until=%s workers=%d targets=%s",
            self.mode,
            until.isoformat(),
            len(self.planned_calls),
            self._describe_targets(),
        )
        self._run_workers(until=until, exit_after_window=False)
        self._finish_run("trial_finished")

    def _describe_targets(self) -> str:
        return ",".join(f"{p.key}={p.interval_sec}s" for p in self.planned_calls)

    def _run_workers(self, *, until: datetime | None, exit_after_window: bool) -> None:
        jobs: list[Job] = [
            (
                f"collector-{planned.key}",
                partial(
                    self._worker_main,
                    planned,
                    until=until,
                    exit_after_window=exit_after_window,
                ),
            )
            for planned in self.planned_calls
        ]
        if not jobs:
            logger.warning("no_targets action=exit")
            return
        self._watchdog.start(until=until)
        self._runner.run_all(jobs, on_poll=self.check_stalled)

    # -- 워치독 -------------------------------------------------------------------
    def check_stalled(self) -> list[str]:
        """창 안에서 max(3 × 주기, 60초) 넘게 시도가 없는 대상을 ERROR 로 남긴다."""
        return self._watchdog.check(to_kst(self.clock.now()), self.planned_calls)

    def _finish_run(self, event: str) -> None:
        self._log_summary(event)
        self._persist_status()

    def _worker_main(
        self, planned: PlannedCall, *, until: datetime | None, exit_after_window: bool
    ) -> None:
        """작업자 스레드의 입구. 루프 밖으로 예외가 새어도 다시 들어가 수집을 이어 간다."""
        while not self.is_stopping:
            try:
                self._worker_loop(planned, until=until, exit_after_window=exit_after_window)
                return
            except Exception as exc:
                logger.error(
                    "worker_restarted target=%s error=%s",
                    planned.key,
                    describe_exception(exc, self.redactor),
                )
                self._sleep(WORKER_CRASH_BACKOFF_SEC)

    def _worker_loop(
        self, planned: PlannedCall, *, until: datetime | None, exit_after_window: bool
    ) -> None:
        """한 대상의 루프. until 이 있으면 시운전(창 무시), 없으면 수집 창 안에서만 호출한다."""
        is_trial = until is not None
        last_tick: datetime | None = None
        while not self.is_stopping:
            has_moved_on = False
            try:
                now = to_kst(self.clock.now())
                tick = next_tick(now, last_tick, planned.interval_sec)
                if until is not None and tick >= until:
                    return
                if not is_trial and not is_in_window(tick):
                    if exit_after_window and is_today_window_over(tick):
                        self._note_outside_window(planned.key, now, None)
                        logger.info(
                            "worker_exit target=%s reason=window_over now=%s",
                            planned.key,
                            now.isoformat(),
                        )
                        return
                    next_start = next_window_start(tick)
                    self._note_outside_window(planned.key, now, next_start)
                    self.sleep_until(next_start)
                    last_tick = None
                    has_moved_on = True
                    continue
                self.sleep_until(tick)
                if self.is_stopping:
                    return
                if last_tick is not None:
                    self._record_skipped(planned, last_tick, tick)
                if not is_trial:
                    self._note_window_entered(planned.key, tick)
                last_tick = tick
                has_moved_on = True
                self.poll_target(planned)
                self._maybe_heartbeat()
            except Exception as exc:
                logger.error(
                    "cycle_crashed target=%s tick=%s error=%s",
                    planned.key,
                    last_tick.isoformat() if last_tick else None,
                    describe_exception(exc, self.redactor),
                )
                if not has_moved_on:
                    self._sleep(WORKER_CRASH_BACKOFF_SEC)

    def _record_skipped(self, planned: PlannedCall, last_tick: datetime, tick: datetime) -> None:
        interval = timedelta(seconds=planned.interval_sec)
        skipped = int((tick - last_tick) / interval) - 1
        if skipped <= 0:
            return
        with self._status_lock:
            self.status.add_target_skipped(planned.key, planned.interval_sec, skipped)
        logger.warning(
            "cycles_skipped target=%s count=%d from=%s to=%s reason=late_cycle",
            planned.key,
            skipped,
            (last_tick + interval).isoformat(),
            (tick - interval).isoformat(),
        )

    def _note_window_entered(self, key: str, tick: datetime) -> None:
        log = self._window_log
        with self._status_lock:
            log.in_window_keys.add(key)
            if log.entered_day == tick.date():
                return
            log.entered_day = tick.date()
        logger.info("window_entered at=%s", tick.isoformat())

    def _note_outside_window(self, key: str, now: datetime, next_start: datetime | None) -> None:
        day = now.date()
        log = self._window_log
        with self._status_lock:
            log.in_window_keys.discard(key)
            is_last_out = not log.in_window_keys
            is_closing = is_last_out and log.entered_day == day and log.closed_day != day
            if is_closing:
                log.closed_day = day
            is_new_wait = next_start is not None and next_start != log.announced_next_start
            if is_new_wait:
                log.announced_next_start = next_start
            has_rolled = self.status.roll_to(day)
            was_in_window = False
            if is_last_out:
                was_in_window = self.status.data.get("in_window") is not False
                self.status.set_in_window(False)
        if is_closing:
            self._log_summary("window_closed")
        if is_new_wait and next_start is not None:
            logger.info("outside_window sleep_until=%s", next_start.isoformat())
        if is_closing or is_new_wait or has_rolled or was_in_window:
            self._persist_status()

    def _maybe_heartbeat(self) -> None:
        now = to_kst(self.clock.now())
        log = self._window_log
        with self._status_lock:
            if log.last_heartbeat is None:
                log.last_heartbeat = now
                return
            if (now - log.last_heartbeat).total_seconds() < HEARTBEAT_EVERY_SEC:
                return
            log.last_heartbeat = now
        self._log_summary("heartbeat")

    def _log_summary(self, event: str) -> None:
        with self._status_lock:
            data = self.status.data
            apis = " ".join(
                f"{service}={c.get('calls', 0)}/{c.get('success', 0)}/{c.get('failure', 0)}"
                for service, c in sorted(data.get("apis", {}).items())
            )
            targets = " ".join(
                f"{key.split(':', 1)[-1]}="
                f"{t.get('calls', 0)}/{t.get('failure', 0)}/{t.get('skipped_cycles', 0)}"
                for key, t in data.get("targets", {}).items()
            )
            day, last_success = data.get("date"), data.get("last_success_at")
        logger.info(
            "%s date=%s calls/success/failure: %s targets calls/failure/skipped: %s "
            "last_success_at=%s",
            event,
            day,
            apis or "-",
            targets or "-",
            last_success,
        )
