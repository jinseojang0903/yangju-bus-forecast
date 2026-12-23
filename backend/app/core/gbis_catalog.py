"""시간대·수집 창·양주시 광역 노선 카탈로그·GBIS 엔드포인트 및 호출 한도."""

import math
from dataclasses import dataclass
from datetime import time
from typing import Final
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# 시간대와 수집 창
# ---------------------------------------------------------------------------
TIMEZONE_NAME: Final = "Asia/Seoul"
KST: Final = ZoneInfo(TIMEZONE_NAME)


@dataclass(frozen=True)
class CollectWindow:
    """평일(월~금) start 이상 end 미만(KST)에 호출한다.

    대상별 주기는 TargetRoute.interval_sec·CollectTarget.arrival_interval_sec 에 있다.
    interval_sec 는 주기를 따로 정하지 않은 곳(기본 인자)의 기본 간격이다.
    """

    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)  # datetime.weekday(): 월=0 … 금=4
    start: time = time(5, 30)
    end: time = time(10, 15)
    interval_sec: int = 60


COLLECT_WINDOW: Final = CollectWindow()
# 잠에서 경계보다 늦게 깨어났을 때 그 경계의 호출로 인정하는 여유(초). 운영값.
TICK_GRACE_SEC: Final = 5.0
# 수집 주기 허용 범위(초). 86400 의 약수여야 KST 자정 기준 경계가 매일 같다.
TRIAL_INTERVAL_MIN_SEC: Final = 10
TRIAL_INTERVAL_MAX_SEC: Final = 60


# ---------------------------------------------------------------------------
# 수집 대상 노선 및 정류장
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TargetRoute:
    route_name: str  # 로그·상태 파일·--only-route 에 쓰는 이름. 목록 안에서 겹치지 않아야 한다
    alight_station_name: str = ""  # 잠실행 하차 정류장 이름(라벨 대상만 사용)
    route_id: str | None = None
    interval_sec: int = 60  # 위치 API 호출 주기(초)
    collect: bool = True  # False 면 목록에만 두고 호출하지 않는다
    label_target: bool = False  # 운행편·라벨·DB 적재 대상(G1300·1306)
    is_reserved: bool = False  # 예약버스(P 노선)
    is_night: bool = False  # 심야 전용
    note: str = ""


@dataclass(frozen=True)
class CollectTarget:
    board_station_name: str
    direction_label: str
    destination_name: str
    routes: tuple[TargetRoute, ...]  # 라벨 대상 노선(discover·라벨 모듈 사용)
    board_station_id: str | None = None  # 덕현초교(잠실행) stationId
    arrival_interval_sec: int = 60  # 도착 API 호출 주기(초)
    walk_minutes_allowed: int = 0
    transfers_allowed: int = 0
    region_keyword: str = "양주"
    route_catalog: tuple[TargetRoute, ...] = ()

    @property
    def collect_routes(self) -> tuple[TargetRoute, ...]:
        """위치 API 를 부르는 노선(목록 순서). route_id 가 없는 노선도 들어 있다."""
        return tuple(r for r in (self.route_catalog or self.routes) if r.collect)


# 하차 정류장 ID(F04): G1300 잠실광역환승센터 123000611(순번 30, 회차 지점),
# 1306 잠실역.잠실대교남단(중) 123000002(순번 26, 회차 지점).
ROUTE_G1300: Final = TargetRoute(
    route_name="G1300",
    alight_station_name="잠실광역환승센터",
    route_id="235000092",
    interval_sec=10,
    label_target=True,
)
ROUTE_1306: Final = TargetRoute(
    route_name="1306",
    alight_station_name="잠실역",
    route_id="235000123",
    interval_sec=30,
    label_target=True,
)

OTHER_ROUTE_INTERVAL_SEC: Final = 40
YANGJU_ROUTES: Final = (
    ROUTE_G1300,
    ROUTE_1306,
    TargetRoute(
        route_name="1100",
        route_id="235000085",
        interval_sec=OTHER_ROUTE_INTERVAL_SEC,
        note="덕정역→마들역. 남양주 1100(222000074)과 다른 노선",
    ),
    TargetRoute(route_name="1101", route_id="235000115", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(route_name="1304", route_id="235000118", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(route_name="1407", route_id="235000131", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(route_name="8300", route_id="235000120", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(route_name="8906", route_id="235000103", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(route_name="G1200", route_id="235000104", interval_sec=OTHER_ROUTE_INTERVAL_SEC),
    TargetRoute(
        route_name="P9601(출근)",
        route_id="233000371",
        interval_sec=OTHER_ROUTE_INTERVAL_SEC,
        is_reserved=True,
    ),
    TargetRoute(
        route_name="P9602(출근)",
        route_id="233000373",
        interval_sec=OTHER_ROUTE_INTERVAL_SEC,
        is_reserved=True,
    ),
    TargetRoute(
        route_name="P9603(출근)",
        route_id="235000127",
        interval_sec=OTHER_ROUTE_INTERVAL_SEC,
        is_reserved=True,
    ),
    # 아래는 목록에만 둔다(collect=False).
    TargetRoute(route_name="G1300N", route_id="235000116", collect=False, is_night=True),
    TargetRoute(
        route_name="P9601(퇴근)",
        route_id="233000372",
        collect=False,
        is_reserved=True,
        note="퇴근 편. 아침 창에 운행하지 않는다",
    ),
    TargetRoute(
        route_name="P9602(퇴근)",
        route_id="233000374",
        collect=False,
        is_reserved=True,
        note="퇴근 편. 아침 창에 운행하지 않는다",
    ),
    TargetRoute(
        route_name="P9603(퇴근)",
        route_id="235000128",
        collect=False,
        is_reserved=True,
        note="퇴근 편. 아침 창에 운행하지 않는다",
    ),
    TargetRoute(
        route_name="3800",
        route_id="218000151",
        collect=False,
        note="양주를 지나는 타 시 관할 노선. 수집 여부 확인 대기",
    ),
    TargetRoute(
        route_name="8109",
        route_id="234001236",
        collect=False,
        note="양주를 지나는 타 시 관할 노선. 수집 여부 확인 대기",
    ),
)

# 덕현초교.덕고개 잠실행 stationId. 수집 대상과 노선 지도(내 정류장 강조)가 함께 쓴다.
BOARD_STATION_ID: Final = "235000392"

COLLECT_TARGET: Final = CollectTarget(
    board_station_name="덕현초교",
    direction_label="잠실행",
    destination_name="잠실",
    routes=(ROUTE_G1300, ROUTE_1306),
    board_station_id=BOARD_STATION_ID,
    arrival_interval_sec=30,
    walk_minutes_allowed=0,
    transfers_allowed=0,
    route_catalog=YANGJU_ROUTES,
)


# ---------------------------------------------------------------------------
# GBIS (공공데이터포털 경기도 v2) 엔드포인트 및 호출 한도
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GbisEndpoint:
    api: str  # 오퍼레이션 이름. JSONL 의 api 값
    service: str  # 하루 호출 한도를 세는 단위(공공데이터포털 API)
    url: str
    list_key: str  # response.msgBody 안의 목록 이름


GBIS_BASE_URL: Final = "https://apis.data.go.kr/6410000"

GBIS_BUS_LOCATION: Final = GbisEndpoint(
    api="getBusLocationListv2",
    service="buslocationservice",
    url=f"{GBIS_BASE_URL}/buslocationservice/v2/getBusLocationListv2",
    list_key="busLocationList",
)
GBIS_BUS_ARRIVAL: Final = GbisEndpoint(
    api="getBusArrivalListv2",
    service="busarrivalservice",
    url=f"{GBIS_BASE_URL}/busarrivalservice/v2/getBusArrivalListv2",
    list_key="busArrivalList",
)
GBIS_ROUTE_LIST: Final = GbisEndpoint(
    api="getBusRouteListv2",
    service="busrouteservice",
    url=f"{GBIS_BASE_URL}/busrouteservice/v2/getBusRouteListv2",
    list_key="busRouteList",
)
GBIS_ROUTE_INFO: Final = GbisEndpoint(
    api="getBusRouteInfoItemv2",
    service="busrouteservice",
    url=f"{GBIS_BASE_URL}/busrouteservice/v2/getBusRouteInfoItemv2",
    list_key="busRouteInfoItem",
)
GBIS_ROUTE_STATIONS: Final = GbisEndpoint(
    api="getBusRouteStationListv2",
    service="busrouteservice",
    url=f"{GBIS_BASE_URL}/busrouteservice/v2/getBusRouteStationListv2",
    list_key="busRouteStationList",
)
GBIS_ENDPOINTS: Final = (
    GBIS_BUS_LOCATION,
    GBIS_BUS_ARRIVAL,
    GBIS_ROUTE_LIST,
    GBIS_ROUTE_INFO,
    GBIS_ROUTE_STATIONS,
)

# msgHeader.resultCode. 숫자 문자열은 앞의 0 을 떼고 비교한다("00" → "0").
GBIS_SUCCESS_CODES: Final = frozenset({"0"})
GBIS_NO_RESULT_CODES: Final = frozenset({"4"})
GBIS_GATEWAY_ERROR_MARKERS: Final = ("OpenAPI_ServiceResponse", "returnAuthMsg", "cmmMsgHeader")
GBIS_QUOTA_EXCEEDED_MARKER: Final = "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"
GBIS_QUOTA_EXCEEDED_REASON_CODES: Final = frozenset({"22"})
QUOTA_THROTTLE_AFTER_CONSECUTIVE: Final = 3
QUOTA_THROTTLE_PROBE_INTERVAL_SEC: Final = 300
WORKER_STALL_INTERVALS: Final = 3
WORKER_STALL_MIN_SEC: Final = 60
GBIS_HTTP_TIMEOUT_SEC: Final = 10.0
CALL_TIMEOUT_MARGIN_SEC: Final = 2.0


def call_timeout_sec(interval_sec: int) -> float:
    """대상 주기에 맞춘 HTTP 타임아웃(초): min(10초, 주기 − 2초), 최소 1초."""
    return max(1.0, min(GBIS_HTTP_TIMEOUT_SEC, interval_sec - CALL_TIMEOUT_MARGIN_SEC))


@dataclass(frozen=True)
class ApiQuota:
    daily_limit: int  # 공공데이터포털 하루 한도
    safe_limit: int  # 실제 호출 수가 여기에 닿으면 그날 그 API 의 모든 호출을 멈춘다
    planned_max: int  # 정식 수집 하루 예상 호출 상한. 넘는 설정이면 run 이 시작하지 않는다


@dataclass(frozen=True)
class CallLimits:
    location: ApiQuota = ApiQuota(daily_limit=10_000, safe_limit=9_800, planned_max=9_000)
    arrival: ApiQuota = ApiQuota(daily_limit=1_000, safe_limit=980, planned_max=950)
    route_daily_limit: int = 4
    route_service: str = GBIS_ROUTE_LIST.service
    route_api_daily_limit: int = 1_000
    other: ApiQuota = ApiQuota(daily_limit=1_000, safe_limit=980, planned_max=950)

    def quota_for(self, service: str) -> ApiQuota:
        if service == GBIS_BUS_LOCATION.service:
            return self.location
        if service == GBIS_BUS_ARRIVAL.service:
            return self.arrival
        if service == self.route_service:
            return ApiQuota(
                daily_limit=self.route_api_daily_limit,
                safe_limit=self.route_daily_limit,
                planned_max=self.route_daily_limit,
            )
        return self.other

    def safe_limit_for(self, service: str) -> int:
        return self.quota_for(service).safe_limit

    def planned_max_for(self, service: str) -> int:
        return self.quota_for(service).planned_max

    def as_dict(self) -> dict[str, dict[str, int]]:
        """상태 파일·status 출력용. 서비스 → {daily_limit, safe_limit, planned_max}."""
        services = (GBIS_BUS_LOCATION.service, GBIS_BUS_ARRIVAL.service, self.route_service)
        return {
            s: {
                "daily_limit": self.quota_for(s).daily_limit,
                "safe_limit": self.quota_for(s).safe_limit,
                "planned_max": self.quota_for(s).planned_max,
            }
            for s in services
        }


CALL_LIMITS: Final = CallLimits()


def _seconds_of_day(moment: time) -> int:
    return moment.hour * 3600 + moment.minute * 60 + moment.second


def _boundaries_in_window(interval_sec: int, window: CollectWindow) -> int:
    """창 [start, end) 안에 있는 KST 자정 기준 interval_sec 배수 경계의 수."""
    start, end = _seconds_of_day(window.start), _seconds_of_day(window.end)
    return math.ceil(end / interval_sec) - math.ceil(start / interval_sec)


def target_intervals(target: CollectTarget = COLLECT_TARGET) -> dict[str, int]:
    """대상별 정식 주기(초). 키는 'location:<노선>', 'arrival:<정류장>'. ID 없는 대상은 뺀다."""
    intervals = {
        f"location:{r.route_name}": r.interval_sec for r in target.collect_routes if r.route_id
    }
    if target.board_station_id:
        intervals[f"arrival:{target.board_station_name}"] = target.arrival_interval_sec
    return intervals


def planned_daily_calls(
    target: CollectTarget = COLLECT_TARGET, window: CollectWindow = COLLECT_WINDOW
) -> dict[str, int]:
    """정식 수집의 API(서비스)별 하루 예상 호출 수(창 시작 포함·끝 제외 경계 수의 합)."""
    planned: dict[str, int] = {}
    for route in target.collect_routes:
        if route.route_id:
            service = GBIS_BUS_LOCATION.service
            planned[service] = planned.get(service, 0) + _boundaries_in_window(
                route.interval_sec, window
            )
    if target.board_station_id:
        service = GBIS_BUS_ARRIVAL.service
        planned[service] = planned.get(service, 0) + _boundaries_in_window(
            target.arrival_interval_sec, window
        )
    return planned
