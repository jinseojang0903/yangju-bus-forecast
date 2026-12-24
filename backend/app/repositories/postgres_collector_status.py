"""PostgreSQL(`raw_poll`) 기반 수집 상태 저장소(CollectorStatusStore).

Vercel 등 수집기 디스크(`status.json`)와 분리된 API 서버가 `raw_poll` 테이블의
최근 호출 기록을 집계해 `/api/v1/health` 와 `/api/v1/health/detail` 에 실시간 수집 상태를 제공한다.
DB 에는 라벨 대상 노선(G1300·1306)과 덕현초교 도착 호출만 적재되므로, 상태 판정 시에도
해당 적재 대상만 감시 대상(`monitored_targets`)으로 전달한다.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from app.core.gbis_catalog import (
    COLLECT_TARGET,
    GBIS_BUS_ARRIVAL,
    GBIS_BUS_LOCATION,
    GBIS_NO_RESULT_CODES,
    GBIS_QUOTA_EXCEEDED_REASON_CODES,
    KST,
    QUOTA_THROTTLE_AFTER_CONSECUTIVE,
    CollectTarget,
)
from app.loader.store import connect_kwargs
from app.repositories.collector_status import CollectorStatusRead

logger = logging.getLogger(__name__)


def _to_kst(moment: datetime) -> datetime:
    return moment.astimezone(KST)


def db_monitored_targets(target: CollectTarget = COLLECT_TARGET) -> dict[str, int]:
    """DB(`raw_poll`)에 적재되는 수집 대상과 주기(초)."""
    monitored = {
        f"location:{r.route_name}": r.interval_sec
        for r in target.routes
        if r.route_id and r.label_target
    }
    if target.board_station_id:
        monitored[f"arrival:{target.board_station_name}"] = target.arrival_interval_sec
    return monitored


class PostgresCollectorStatusRepository:
    """`raw_poll` 테이블에서 오늘 수집 현황과 최근 성공 시각을 집계한다."""

    def __init__(
        self,
        database_url: str,
        *,
        sslrootcert: Path | str | None = None,
        require_ssl: bool = True,
        target: CollectTarget = COLLECT_TARGET,
        clock: Callable[[], datetime] = lambda: datetime.now(KST),
    ) -> None:
        self._database_url = database_url
        self._connect_kwargs = connect_kwargs(
            database_url,
            sslrootcert=str(sslrootcert) if sslrootcert is not None else None,
            require_ssl=require_ssl,
        )
        self._target = target
        self._clock = clock
        self._monitored = db_monitored_targets(target)
        self._route_name_by_id = {
            r.route_id: r.route_name for r in target.routes if r.route_id and r.label_target
        }

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._database_url, **self._connect_kwargs)

    def _target_key(self, api: str, route_id: str | None, station_id: str | None) -> str | None:
        if api == GBIS_BUS_LOCATION.api and route_id in self._route_name_by_id:
            return f"location:{self._route_name_by_id[route_id]}"
        if api == GBIS_BUS_ARRIVAL.api and station_id == self._target.board_station_id:
            return f"arrival:{self._target.board_station_name}"
        return None

    def read(self) -> CollectorStatusRead:
        try:
            return self._read_from_db()
        except Exception as exc:  # 경계: DB 장애 시 degraded 근거로 넘긴다(접속정보 비노출)
            logger.warning("postgres_collector_status_unreadable error=%s", type(exc).__name__)
            return CollectorStatusRead("unreadable", None, monitored_targets=self._monitored)

    def _read_from_db(self) -> CollectorStatusRead:
        now = _to_kst(self._clock())
        today = now.date()
        day_start = datetime.combine(today, datetime.min.time(), tzinfo=KST)
        day_end = day_start + timedelta(days=1)

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    count(*) > 0 AS has_any,
                    max(collected_at) FILTER (WHERE ok) AS last_success_at
                FROM public.raw_poll
                """
            )
            overview = cur.fetchone()
            if overview is None or not overview[0]:
                return CollectorStatusRead("missing", None, monitored_targets=self._monitored)

            overall_last_success: datetime | None = (
                _to_kst(overview[1]) if overview[1] is not None else None
            )

            cur.execute(
                """
                SELECT api, route_id, station_id, ok, result_code, collected_at, interval_sec
                FROM public.raw_poll
                WHERE collected_at >= %s AND collected_at < %s
                ORDER BY collected_at ASC, raw_poll_id ASC
                """,
                (day_start, day_end),
            )
            rows = cur.fetchall()

        apis: dict[str, dict[str, Any]] = {
            GBIS_BUS_LOCATION.service: {
                "calls": 0,
                "failure": 0,
                "quota_exceeded": 0,
                "consecutive_quota": 0,
                "throttled": False,
            },
            GBIS_BUS_ARRIVAL.service: {
                "calls": 0,
                "failure": 0,
                "quota_exceeded": 0,
                "consecutive_quota": 0,
                "throttled": False,
            },
        }
        targets: dict[str, dict[str, Any]] = {}

        for api, route_id, station_id, ok, result_code, collected_at, interval_sec in rows:
            service = (
                GBIS_BUS_LOCATION.service
                if api == GBIS_BUS_LOCATION.api
                else GBIS_BUS_ARRIVAL.service
            )
            api_bucket = apis[service]
            api_bucket["calls"] += 1
            is_quota = result_code in GBIS_QUOTA_EXCEEDED_REASON_CODES
            if ok:
                api_bucket["consecutive_quota"] = 0
                api_bucket["throttled"] = False
            else:
                api_bucket["failure"] += 1
                if is_quota:
                    api_bucket["quota_exceeded"] += 1
                    api_bucket["consecutive_quota"] += 1
                    if api_bucket["consecutive_quota"] >= QUOTA_THROTTLE_AFTER_CONSECUTIVE:
                        api_bucket["throttled"] = True
                else:
                    api_bucket["consecutive_quota"] = 0

            key = self._target_key(api, route_id, station_id)
            if key is None:
                continue
            bucket = targets.setdefault(
                key,
                {
                    "interval_sec": self._monitored.get(key, interval_sec or 0),
                    "calls": 0,
                    "failure": 0,
                    "empty": 0,
                    "skipped_cycles": 0,
                    "consecutive_failures": 0,
                    "last_success_at": None,
                },
            )
            if interval_sec:
                bucket["interval_sec"] = int(interval_sec)
            bucket["calls"] += 1
            if ok:
                bucket["consecutive_failures"] = 0
                bucket["last_success_at"] = _to_kst(collected_at).isoformat()
                if result_code in GBIS_NO_RESULT_CODES:
                    bucket["empty"] += 1
            else:
                bucket["failure"] += 1
                bucket["consecutive_failures"] += 1

        # 내부 집계용 키 제거
        for api_bucket in apis.values():
            api_bucket.pop("consecutive_quota", None)

        status_date = (
            today.isoformat()
            if rows
            else (overall_last_success.date().isoformat() if overall_last_success else "")
        )
        data: dict[str, Any] = {
            "date": status_date,
            "last_success_at": (
                overall_last_success.isoformat() if overall_last_success is not None else None
            ),
            "apis": apis,
            "targets": targets,
        }
        return CollectorStatusRead("ok", data, monitored_targets=self._monitored)
