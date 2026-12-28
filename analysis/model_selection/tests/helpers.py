"""가짜 평가 표. 실제 수집 데이터가 아니며 도구가 규칙대로 도는지만 확인한다."""

import csv
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from model_selection.dataset import KST, REQUIRED_COLUMNS, EvalRow
from model_selection.protocol import LEAD_TIMES_MIN

FIRST_DAY = date(2027, 1, 4)


def weekdays(count: int, start: date = FIRST_DAY) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def make_row(
    day: date = FIRST_DAY,
    *,
    trip: int = 1,
    lead: int = 10,
    route: str = "G1300",
    seats: int = 5,
    headway: float = 8.0,
    n: int = 20,
    k: int = 5,
    has_enough_cases: bool = True,
    label: int = 0,
) -> EvalRow:
    arrival = datetime(day.year, day.month, day.day, 6, 30, tzinfo=KST) + timedelta(minutes=trip)
    return EvalRow(
        trip_key=f"{day.isoformat()}_1_{trip}_1",
        service_date=day,
        route_name=route,
        lead_time_min=lead,
        reference_at=arrival - timedelta(minutes=lead),
        seats=seats,
        headway_min=headway,
        has_enough_cases=has_enough_cases,
        case_count=n,
        full_case_count=k,
        label=label,
    )


def make_rows(day_count: int, *, trips_per_day: int = 12, seed: int = 7) -> list[EvalRow]:
    """남은 좌석이 적을수록 만차가 되기 쉬운 가짜 운행."""
    rng = np.random.default_rng(seed)
    rows: list[EvalRow] = []
    for day in weekdays(day_count):
        for trip in range(1, trips_per_day + 1):
            seats = int(rng.integers(0, 30))
            label = int(rng.random() < 1 / (1 + np.exp((seats - 10) / 3)))
            for lead in LEAD_TIMES_MIN:
                rows.append(
                    make_row(
                        day,
                        trip=trip,
                        lead=lead,
                        route="1306" if trip % 4 == 0 else "G1300",
                        seats=seats,
                        headway=float(rng.integers(3, 20)),
                        k=6,
                        has_enough_cases=trip != 1,
                        label=label,
                    )
                )
    return rows


def as_record(row: EvalRow, **overrides: str) -> dict[str, str]:
    record = {
        "trip_key": row.trip_key,
        "service_date": row.service_date.isoformat(),
        "route_name": row.route_name,
        "lead_time_min": str(row.lead_time_min),
        "reference_at": row.reference_at.isoformat(),
        "seats": str(row.seats),
        "headway_min": f"{row.headway_min:.2f}",
        "status": "ok" if row.has_enough_cases else "insufficient_cases",
        "uncomputable_reason": "",
        "n": str(row.case_count),
        "k": str(row.full_case_count),
        "label": str(row.label),
        "rules_version": "2026-10-06.1",
        "label_rule_version": "f06-v1",
    }
    return record | overrides


def write_csv(path: Path, records: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=REQUIRED_COLUMNS)
        writer.writeheader()
        writer.writerows(records)
    return path
