"""구간 소요시간 90백분위 계산(CLAUDE.md '도착 시각과 대안 추천').

목적지 도착(늦은 경우) = 내 정류장 도착 + 같은 노선·평일·30분대·최근 10평일 구간 소요시간 90백분위.
소요 기록이 rules.travel_time_min_records(10)건 미만이면 None('도착시각 미제공').
백분위는 보수적이고 정수 초로 결정론적인 nearest-rank 방식(ceil(p / 100 * n) - 1)을 쓴다.
"""

import math
from collections.abc import Sequence
from datetime import datetime

from app.core.gbis_catalog import COLLECT_WINDOW, KST, CollectWindow
from app.core.rules import ARRIVAL_RULES, ArrivalRules
from app.forecast.interfaces import SegmentTimeRecord


def time_bin_for(moment: datetime, bin_minutes: int = ARRIVAL_RULES.time_bin_minutes) -> str:
    """KST 시각을 bin_minutes 단위 시작 시각 "HH:MM" 으로 내린다(예: 07:42 → "07:30")."""
    if moment.tzinfo is None:
        raise ValueError("시간대가 없는 datetime 은 받지 않는다")
    if bin_minutes <= 0 or 60 % bin_minutes != 0:
        raise ValueError(f"bin_minutes 는 60 의 양의 약수여야 한다: {bin_minutes}")
    local = moment.astimezone(KST)
    minute = (local.minute // bin_minutes) * bin_minutes
    return f"{local.hour:02d}:{minute:02d}"


def segment_p90(
    route: str,
    time_bin: str,
    history: Sequence[SegmentTimeRecord],
    rules: ArrivalRules | None = None,
    *,
    window: CollectWindow = COLLECT_WINDOW,
) -> int | None:
    """구간 소요시간 90백분위(초). 기록이 rules.travel_time_min_records 건 미만이면 None.

    - 같은 노선(route)·30분대(time_bin)·평일(주말·공휴일·시운전 제외)·양수 duration_sec 만 쓴다.
    - 조건에 맞는 기록 중 가장 최근 rules.travel_time_recent_weekdays 평일치만 모은다.
    - 모인 건수가 rules.travel_time_min_records 미만이면 None.
    - nearest-rank 백분위: 정렬된 목록에서 ceil(percentile / 100 * count) - 1 번째 값(초).
    """
    active_rules = rules or ARRIVAL_RULES
    eligible = [
        rec
        for rec in history
        if rec.route_id == route
        and rec.time_bin == time_bin
        and not rec.is_trial
        and not rec.is_holiday
        and rec.duration_sec > 0
        and rec.service_date.weekday() in window.weekdays
    ]
    if not eligible:
        return None

    recent_dates = sorted({rec.service_date for rec in eligible}, reverse=True)[
        : active_rules.travel_time_recent_weekdays
    ]
    allowed_dates = set(recent_dates)
    durations = sorted(rec.duration_sec for rec in eligible if rec.service_date in allowed_dates)
    if len(durations) < active_rules.travel_time_min_records:
        return None

    rank = math.ceil((active_rules.travel_time_percentile / 100) * len(durations))
    index = max(0, min(len(durations) - 1, rank - 1))
    return durations[index]
