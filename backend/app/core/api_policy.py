"""예보 API 운영 정책 상수(서비스 시간, 캐시, 헬스, 노선 지도, 호출 제한)."""

from dataclasses import dataclass
from datetime import date, time
from typing import Final

from app.core.gbis_catalog import BOARD_STATION_ID, ROUTE_1306, ROUTE_G1300

API_PREFIX: Final = "/api/v1"


@dataclass(frozen=True)
class ServiceHours:
    """예보 서비스 시간(계약 2.2절). 수집 시간 자체는 COLLECT_WINDOW 를 쓴다."""

    # 예보 대상: 내 정류장 도착 start 이상 end 미만(06:00~08:59).
    forecast_arrival_start: time = time(6, 0)
    forecast_arrival_end: time = time(9, 0)
    # 다음 예보 시작 시각. 06:00 도착 버스의 15분 예보 시각.
    forecast_start: time = time(5, 45)
    # 대한민국 법정 공휴일(holidays 라이브러리) 외에 추가로 예보를 쉬는 날(임시공휴일 등).
    holidays: tuple[date, ...] = (date(2026, 10, 9),)


SERVICE_HOURS: Final = ServiceHours()
SERVICE_OUTSIDE_MESSAGE: Final = "지금은 예보 시간이 아니에요"
# 수집 데이터가 이보다 오래되면 stale(계약 1.3·10장, 초기 60초).
STALE_AFTER_SEC: Final = 60
# 스냅샷 캐시(계약 1.3절): (정류장, 목적지, 마감) 조합별 10초.
SNAPSHOT_CACHE_TTL_SEC: Final = 10
SNAPSHOT_CACHE_MAX_ENTRIES: Final = 1024
# nextRefreshAt = 가장 짧은 대상 주기의 다음 경계 + 이 여유(초).
NEXT_REFRESH_MARGIN_SEC: Final = 3
# /health: 수집 시간 안에서 대상의 마지막 성공이 주기 × 이 배수보다 오래됐거나
# 연속 실패가 아래 수 이상이면 degraded(계약 4.1절).
HEALTH_STALE_INTERVAL_MULTIPLIER: Final = 3
HEALTH_DEGRADED_CONSECUTIVE_FAILURES: Final = 3
# HEALTH_DETAIL_TOKEN 이 이보다 짧으면 설정되지 않은 것으로 보고 상세는 항상 404.
HEALTH_DETAIL_TOKEN_MIN_LENGTH: Final = 32
# POST 본문 상한(바이트). 넘으면 본문을 읽기 전에 400.
MAX_REQUEST_BODY_BYTES: Final = 4096

# ---------------------------------------------------------------------------
# 노선 지도: 정류장 좌표와 최신 수집 차량 위치(계약 4.8절, F02 지도)
# ---------------------------------------------------------------------------
ROUTE_POSITIONS_ROUTES: Final = (ROUTE_G1300, ROUTE_1306)
ROUTE_POSITIONS_TARGET_STATION_ID: Final = BOARD_STATION_ID
ROUTE_POSITIONS_CACHE_TTL_SEC: Final = SNAPSHOT_CACHE_TTL_SEC
ROUTE_POSITIONS_LOOKBACK_DAYS: Final = 7
ROUTE_POSITIONS_INCLUDE_TRIAL: Final = True
RAW_POLL_TAIL_CHUNK_BYTES: Final = 256 * 1024
RAW_POLL_TAIL_MAX_BYTES_PER_FILE: Final = 4 * 1024 * 1024


@dataclass(frozen=True)
class RateLimitRule:
    limit: int  # window_sec 안에 허용하는 호출 수
    window_sec: int


@dataclass(frozen=True)
class ApiRateLimits:
    """IP 별 호출 횟수 제한(계약 1.1절). 하루 제한은 최근 24시간(이동 창)으로 센다."""

    snapshot: tuple[RateLimitRule, ...] = (RateLimitRule(limit=30, window_sec=60),)
    explanation: tuple[RateLimitRule, ...] = (RateLimitRule(limit=20, window_sec=60),)
    parse_query: tuple[RateLimitRule, ...] = (
        RateLimitRule(limit=5, window_sec=60),
        RateLimitRule(limit=50, window_sec=86_400),
    )
    # 위 셋을 뺀 나머지 GET 전체가 IP 당 이 한도를 함께 쓴다.
    default_get: tuple[RateLimitRule, ...] = (RateLimitRule(limit=60, window_sec=60),)
    max_tracked_keys: int = 100_000


API_RATE_LIMITS: Final = ApiRateLimits()
