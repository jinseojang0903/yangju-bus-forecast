"""수집기 상태 파일(<데이터폴더>/status.json) 읽기. GBIS 를 부르지 않는다.

파일 형식은 app/collector/status.py 의 StatusStore 가 정한다. 여기서는 읽기만 한다.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from app.collector.status import read_status_file, status_path

logger = logging.getLogger(__name__)

StatusFileState = Literal["missing", "unreadable", "ok"]


@dataclass(frozen=True)
class CollectorStatusRead:
    state: StatusFileState
    data: dict[str, Any] | None  # state 가 ok 일 때만
    # None 이면 settings 의 전체 수집 대상(13개)을 검사한다.
    # DB 적재 대상(G1300·1306·덕현초교 도착)만 모니터링하는 저장소는 대상 맵을 직접 넘긴다.
    monitored_targets: Mapping[str, int] | None = None


class CollectorStatusStore(Protocol):
    """수집기 상태 읽기 인터페이스(로컬 status.json 또는 PostgreSQL raw_poll)."""

    def read(self) -> CollectorStatusRead: ...


class CollectorStatusRepository:
    def __init__(self, data_dir: Path) -> None:
        self._path = status_path(data_dir)

    def read(self) -> CollectorStatusRead:
        try:
            data = read_status_file(self._path)
        except (OSError, ValueError) as exc:
            # 수집기가 쓰는 도중이거나 파일이 깨졌다. degraded 판정 근거로 넘긴다.
            logger.warning("collector_status_unreadable error=%s", type(exc).__name__)
            return CollectorStatusRead("unreadable", None)
        if data is None:
            return CollectorStatusRead("missing", None)
        return CollectorStatusRead("ok", data)
