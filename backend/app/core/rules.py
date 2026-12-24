"""도메인 고정 규칙 상수(CLAUDE.md '바꾸지 않는 규칙') 및 라벨·운행편 상수.

평가 전 사전 고정값을 한곳에서 관리한다. 다른 모듈에 숫자를 다시 쓰지 않는다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final


# ---------------------------------------------------------------------------
# '바꾸지 않는 규칙' (기획안 사전 고정값)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ForecastRules:
    lead_times_min: tuple[int, ...] = (5, 10, 15)
    seat_tolerance: int = 2  # 잔여석 ±2석
    headway_tolerance_min: int = 3  # 앞차 간격 ±3분
    seat_distance_divisor: int = 2  # |잔여석 차| ÷ 2
    headway_distance_divisor: int = 3  # |간격 차| ÷ 3
    max_cases: int = 30
    min_cases_to_show: int = 20  # 이 미만이면 확률을 내지 않는다
    risk_high_min: float = 0.7  # 이상이면 높음
    risk_low_below: float = 0.3  # 미만이면 낮음


@dataclass(frozen=True)
class ArrivalRules:
    travel_time_percentile: int = 90
    travel_time_recent_weekdays: int = 10
    travel_time_min_records: int = 10  # 미만이면 '도착시각 미제공'
    time_bin_minutes: int = 30


@dataclass(frozen=True)
class PublishCriteria:
    field_match_min: float = 0.90
    calibration_error_max_pp: float = 10.0
    alert_probability_min: float = 0.7
    alert_recall_min: float = 0.80
    alert_precision_min: float = 0.80


@dataclass(frozen=True)
class LlmLimits:
    timeout_sec: float = 3.0
    daily_call_limit: int = 300


FORECAST_RULES: Final = ForecastRules()
ARRIVAL_RULES: Final = ArrivalRules()
PUBLISH_CRITERIA: Final = PublishCriteria()
LLM_LIMITS: Final = LlmLimits()

# 응답의 rulesVersion("YYYY-MM-DD.n"). 선행시간 선택·사례 검색·대안 규칙이 바뀌면 올린다.
RULES_VERSION: Final = "2026-10-06.1"
# case_feature.rule_version: 사례 특징(기준 시각·잔여석·간격) 계산 규칙 버전.
CASE_FEATURE_RULE_VERSION: Final = "case-feature-v1"
# trip_label.rule_version: 정답 라벨 규칙 해석(app/labeling/labels.py) 버전.
LABEL_RULE_VERSION: Final = "f06-v1"
# segment_time.rule_version: 구간 소요시간 판정 규칙 버전.
SEGMENT_TIME_RULE_VERSION: Final = "segment-v1"
# 화면에 쓸 선행시간 선택 규칙(계약 2.1절): 이미 시점이 지난 예보 중 가장 최근 것.
LEAD_TIME_SELECTION_RULE: Final = "latest_issued"

# API noSeatProbability = round(k/n, 이 자릿수). DB numeric(5,4) 와 같은 값.
# 위험 등급은 반올림 전 k/n 으로 정한다.
NO_SEAT_PROBABILITY_DECIMALS: Final = 4
# 사례 특징의 '그 시점' 기록 허용 지연(초). 바꾸면 CASE_FEATURE_RULE_VERSION 을 올린다.
CASE_FEATURE_REFERENCE_MAX_AGE_SEC: Final = 60

# ---------------------------------------------------------------------------
# 운행편 재구성·정답 라벨 계산 상수
# ---------------------------------------------------------------------------
# GBIS 버스위치정보 v2 의 stateCd. 0 교차로 통과(이동 중), 1 정류소 도착, 2 정류소 출발.
STATE_PASSING: Final = 0
STATE_ARRIVED: Final = 1
STATE_DEPARTED: Final = 2

# 운행편 나누기 기준(운영값). 앞 기록과의 시간 간격(초) 및 순번 역행 폭.
TRIP_SPLIT_GAP_SEC: Final = 30 * 60
TRIP_SPLIT_SEQ_DROP: Final = 10

# 덕현초교.덕고개 잠실행(board_station_id = 235000392)의 노선별 정류장 순번.
TARGET_STATION_SEQ_BY_ROUTE_NAME: Final[Mapping[str, int]] = MappingProxyType(
    {"G1300": 13, "1306": 11}
)
