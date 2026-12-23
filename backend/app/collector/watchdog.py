"""수집 워커 정체 감시(워치독).

창 안에서 max(3 × 주기, 60초) 넘게 시도가 없는 대상을 ERROR 로 남기고,
재개되면 INFO 로 알린다. 수집기를 멈추지는 않는다.
"""

import logging
import threading
from collections.abc import Sequence
from datetime import datetime

from app.collector.planner import PlannedCall
from app.collector.schedule import is_in_window
from app.core.gbis_catalog import WORKER_STALL_INTERVALS, WORKER_STALL_MIN_SEC

logger = logging.getLogger("app.collector.collector")


class WorkerWatchdog:
    def __init__(self, lock: threading.RLock) -> None:
        self._lock = lock
        self._last_attempt: dict[str, datetime] = {}
        self._stalled_keys: set[str] = set()
        self._watch_since: datetime | None = None
        self._watch_until: datetime | None = None

    def start(self, *, until: datetime | None) -> None:
        with self._lock:
            self._watch_until = until
            self._watch_since = None
            self._stalled_keys.clear()

    def record_attempt(self, key: str, at: datetime) -> None:
        """호출 시도 시각을 기록한다(잠금 안에서 호출)."""
        self._last_attempt[key] = at

    def check(self, now: datetime, planned_calls: Sequence[PlannedCall]) -> list[str]:
        """정체 대상을 판정해 로그를 남기고, 이번에 새로 정체로 판정된 대상 키 목록을 돌려준다."""
        is_watching = (
            now < self._watch_until if self._watch_until is not None else is_in_window(now)
        )
        newly_stalled: list[tuple[PlannedCall, datetime]] = []
        resumed: list[str] = []
        with self._lock:
            if not is_watching:
                self._watch_since = None
                self._stalled_keys.clear()
                return []
            if self._watch_since is None:
                self._watch_since = now
            for planned in planned_calls:
                last = self._last_attempt.get(planned.key)
                since = max(last, self._watch_since) if last is not None else self._watch_since
                limit_sec = max(WORKER_STALL_INTERVALS * planned.interval_sec, WORKER_STALL_MIN_SEC)
                if (now - since).total_seconds() > limit_sec:
                    if planned.key not in self._stalled_keys:
                        self._stalled_keys.add(planned.key)
                        newly_stalled.append((planned, since))
                elif planned.key in self._stalled_keys:
                    self._stalled_keys.discard(planned.key)
                    resumed.append(planned.key)

        for planned, since in newly_stalled:
            logger.error(
                "worker_stalled target=%s since=%s interval_sec=%d now=%s action=log_only",
                planned.key,
                since.isoformat(),
                planned.interval_sec,
                now.isoformat(),
            )
        for key in resumed:
            logger.info("worker_resumed target=%s now=%s", key, now.isoformat())
        return [planned.key for planned, _ in newly_stalled]
