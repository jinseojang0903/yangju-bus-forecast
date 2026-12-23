"""단일 공휴일 판정 모듈.

수집기(schedule), 적재 배치(loader), 예보 서비스 시간(service_time)이 모두 같은 공휴일 기준을
쓰도록 한곳으로 모은다.
"""

from datetime import date
from functools import lru_cache

import holidays

from app.core.api_policy import SERVICE_HOURS, ServiceHours


@lru_cache(maxsize=8)
def _korean_holidays(year: int) -> holidays.HolidayBase:
    return holidays.country_holidays("KR", years=year)


def is_korean_holiday(day: date) -> bool:
    """대한민국 법정 공휴일(대체공휴일 포함)이면 True."""
    return day in _korean_holidays(day.year)


def is_service_holiday(day: date, hours: ServiceHours = SERVICE_HOURS) -> bool:
    """예보·평가에서 휴일로 분류하는 날.

    대한민국 법정 공휴일 또는 설정의 추가 공휴일(hours.holidays)에 해당하면 True 다.
    """
    return is_korean_holiday(day) or day in hours.holidays
