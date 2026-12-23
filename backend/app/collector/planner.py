"""수집 대상 계획·설정 점검과 워커 실행기(ThreadRunner).

Collector 에서 설정 검증·호출 대상 산출·스레드 실행 책임을 분리한 모듈이다.
"""

import logging
import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from app.collector.gbis import CallResult
from app.collector.schedule import validate_trial_interval
from app.core.gbis_catalog import (
    CALL_LIMITS,
    COLLECT_TARGET,
    COLLECT_WINDOW,
    GBIS_BUS_ARRIVAL,
    GBIS_BUS_LOCATION,
    CallLimits,
    CollectTarget,
    GbisEndpoint,
    planned_daily_calls,
)

logger = logging.getLogger("app.collector.collector")

Job = tuple[str, Callable[[], None]]


class WorkerRunner(Protocol):
    def run_all(self, jobs: Sequence[Job], on_poll: Callable[[], object] | None = None) -> None:
        """jobs 를 동시에 돌리고 모두 끝날 때까지 기다린다.

        on_poll 은 기다리는 동안 주기적으로(메인 스레드에서) 부른다(워치독).
        """
        ...


class ThreadRunner:
    """작업자마다 스레드 하나. 메인 스레드는 짧게 나눠 기다려 신호(SIGTERM·Ctrl+C)를 받는다."""

    def __init__(self, join_poll_sec: float = 1.0) -> None:
        self._join_poll_sec = join_poll_sec

    def run_all(self, jobs: Sequence[Job], on_poll: Callable[[], object] | None = None) -> None:
        threads = [threading.Thread(target=fn, name=name, daemon=True) for name, fn in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive():
                thread.join(self._join_poll_sec)
                if on_poll is not None:
                    try:
                        on_poll()
                    except Exception as exc:  # 워치독 실패가 수집 종료를 막으면 안 된다
                        logger.error("watchdog_failed error=%s", type(exc).__name__)


@dataclass(frozen=True)
class PlannedCall:
    endpoint: GbisEndpoint
    params: dict[str, str]
    label: str  # 로그용(노선 이름 또는 정류장 이름)
    interval_sec: int  # 이 대상의 호출 주기(초). JSONL 의 interval_sec
    key: str = ""  # 대상 키 'location:<노선>' / 'arrival:<정류장>'. 상태 파일 targets 의 키


@dataclass(frozen=True)
class PollOutcome:
    planned: PlannedCall
    collected_at: datetime
    result: CallResult | None  # 상한으로 건너뛰면 None
    jsonl_path: Path | None
    skipped_reason: str | None = None


def missing_target_ids(target: CollectTarget) -> list[str]:
    missing: list[str] = []
    seen: set[str] = set()
    for route in (*target.routes, *target.collect_routes):
        if route.route_name in seen:
            continue
        seen.add(route.route_name)
        if not route.route_id:
            missing.append(f"COLLECT_TARGET.routes[{route.route_name}].route_id")
    if not target.board_station_id:
        missing.append(f"COLLECT_TARGET.board_station_id ({target.board_station_name})")
    return missing


def plan_calls(target: CollectTarget, interval_override: int | None = None) -> list[PlannedCall]:
    """호출 대상과 주기(목록 순서).

    interval_override(시운전 --interval-sec)가 있으면 모두 그 간격이다.
    """
    calls = [
        PlannedCall(
            GBIS_BUS_LOCATION,
            {"routeId": str(route.route_id)},
            route.route_name,
            interval_override or route.interval_sec,
            key=f"location:{route.route_name}",
        )
        for route in target.collect_routes
        if route.route_id
    ]
    if target.board_station_id:
        calls.append(
            PlannedCall(
                GBIS_BUS_ARRIVAL,
                {"stationId": str(target.board_station_id)},
                target.board_station_name,
                interval_override or target.arrival_interval_sec,
                key=f"arrival:{target.board_station_name}",
            )
        )
    return calls


def base_interval(calls: list[PlannedCall]) -> int:
    """모든 주기의 최대공약수(참고값. 상태 파일 interval_sec). 대상이 없으면 기본 간격."""
    if not calls:
        return COLLECT_WINDOW.interval_sec
    return math.gcd(*(c.interval_sec for c in calls))


def plan_problems(
    target: CollectTarget = COLLECT_TARGET, limits: CallLimits = CALL_LIMITS
) -> list[str]:
    """정식 수집 설정 점검. 문제가 없으면 빈 목록.

    주기가 허용 범위(10~60초)·86400 약수가 아니거나, 대상 이름이 겹치거나,
    API 별 하루 예상 호출 수가 그 API 의 계획 상한(위치 9,000, 도착 950)을 넘으면 사유를 돌려준다.
    """
    problems: list[str] = []
    calls = plan_calls(target)
    for call in calls:
        try:
            validate_trial_interval(call.interval_sec)
        except ValueError as exc:
            problems.append(
                f"{call.endpoint.api}:{call.label} interval_sec={call.interval_sec} {exc}"
            )
    keys = [c.key for c in calls]
    duplicated = sorted({k for k in keys if keys.count(k) > 1})
    if duplicated:
        problems.append(f"대상 이름이 겹친다: {duplicated}")
    for service, count in planned_daily_calls(target).items():
        planned_max = limits.planned_max_for(service)
        if count > planned_max:
            problems.append(f"{service} 하루 예상 {count}회 > 계획 상한 {planned_max}회")
    return problems
