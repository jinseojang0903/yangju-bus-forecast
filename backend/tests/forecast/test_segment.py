"""구간 소요시간 90백분위(segment_p90) 및 30분대 계산 테스트."""

from datetime import date, datetime, timedelta

import pytest

from app.core.gbis_catalog import KST, ROUTE_1306, ROUTE_G1300
from app.core.rules import ARRIVAL_RULES
from app.forecast.interfaces import SegmentTimeRecord, segment_p90
from app.forecast.segment import time_bin_for

G1300 = str(ROUTE_G1300.route_id)
R1306 = str(ROUTE_1306.route_id)


def _rec(
    day: date,
    duration_sec: int,
    *,
    route_id: str = G1300,
    time_bin: str = "07:30",
    is_trial: bool = False,
    is_holiday: bool = False,
) -> SegmentTimeRecord:
    return SegmentTimeRecord(
        route_id=route_id,
        service_date=day,
        time_bin=time_bin,
        from_seq=13,
        to_seq=30,
        duration_sec=duration_sec,
        is_trial=is_trial,
        is_holiday=is_holiday,
    )


def _weekdays(count: int, start: date = date(2026, 10, 1)) -> list[date]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def test_time_bin_for_rounds_down_to_30_min() -> None:
    assert time_bin_for(datetime(2026, 10, 7, 7, 0, tzinfo=KST)) == "07:00"
    assert time_bin_for(datetime(2026, 10, 7, 7, 29, 59, tzinfo=KST)) == "07:00"
    assert time_bin_for(datetime(2026, 10, 7, 7, 30, 0, tzinfo=KST)) == "07:30"
    assert time_bin_for(datetime(2026, 10, 7, 7, 59, tzinfo=KST)) == "07:30"
    with pytest.raises(ValueError):
        time_bin_for(datetime(2026, 10, 7, 7, 30))


def test_segment_p90_requires_min_10_records() -> None:
    days = _weekdays(9)
    history = [_rec(d, 2000 + i * 10) for i, d in enumerate(days)]
    assert segment_p90(G1300, "07:30", history) is None


def test_segment_p90_computes_nearest_rank_90th_percentile() -> None:
    days = _weekdays(10)
    # 10건: [100, 200, ..., 1000] → ceil(0.9 * 10) = 9번째 값 = 900
    history = [_rec(d, (i + 1) * 100) for i, d in enumerate(days)]
    assert segment_p90(G1300, "07:30", history, ARRIVAL_RULES) == 900


def test_segment_p90_uses_only_recent_10_weekdays() -> None:
    days = _weekdays(12)
    # 오래된 2평일(9999초)은 최근 10평일 창 밖이라 제외되어야 한다.
    history = [_rec(days[0], 9999), _rec(days[1], 9999)]
    history += [_rec(d, 2500) for d in days[2:]]
    assert segment_p90(G1300, "07:30", history) == 2500


def test_segment_p90_excludes_trial_holiday_weekend_other_route_and_bin() -> None:
    days = _weekdays(10)
    history = [_rec(d, 2400) for d in days]
    # 제외 대상에 극단값(9000초)을 섞어도 결과에 영향을 주지 않는다.
    history += [
        _rec(days[-1], 9000, is_trial=True),
        _rec(days[-1], 9000, is_holiday=True),
        _rec(date(2026, 10, 10), 9000),  # 토요일
        _rec(days[-1], 9000, route_id=R1306),
        _rec(days[-1], 9000, time_bin="08:00"),
    ]
    assert segment_p90(G1300, "07:30", history) == 2400
