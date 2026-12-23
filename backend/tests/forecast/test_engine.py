"""실시간 예보 엔진(forecast_bus) 단위 테스트."""

from datetime import date, datetime, timedelta

from app.core.gbis_catalog import BOARD_STATION_ID, KST, ROUTE_G1300
from app.core.rules import CASE_FEATURE_RULE_VERSION, FORECAST_RULES, LABEL_RULE_VERSION
from app.forecast.engine import forecast_bus
from app.forecast.interfaces import BusState, CaseFeature, Forecast, LabeledCase
from app.labeling.records import PositionRecord
from app.labeling.targets import TargetStop
from app.labeling.trips import Trip

G1300 = str(ROUTE_G1300.route_id)
DAY = date(2026, 10, 8)
TARGET = TargetStop(route_id=G1300, route_name="G1300", station_id=BOARD_STATION_ID, station_seq=13)


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 10, 8, hour, minute, second, tzinfo=KST)


def _pos(moment: datetime, seq: int, seats: int, veh_id: str) -> PositionRecord:
    return PositionRecord(
        collected_at=moment,
        route_id=G1300,
        veh_id=veh_id,
        plate_no="경기77바1001",
        station_seq=seq,
        station_id=f"S{seq}",
        state_cd=0,
        remain_seat_cnt=seats,
        route_type_cd=None,
        mode="run",
        interval_sec=10,
        is_holiday=False,
    )


def _trip(veh_id: str, points: tuple[tuple[datetime, int, int], ...]) -> Trip:
    records = tuple(_pos(m, seq, s, veh_id) for m, seq, s in points)
    return Trip(
        service_date=DAY,
        route_id=G1300,
        veh_id=veh_id,
        trip_index=1,
        records=records,
    )


def _history(count: int, zero_count: int, *, lead: int = 10) -> list[LabeledCase]:
    cases: list[LabeledCase] = []
    for i in range(count):
        ref = datetime(2026, 10, 7, 7, 0, tzinfo=KST) + timedelta(minutes=i)
        cases.append(
            LabeledCase(
                feature=CaseFeature(
                    trip_key=f"2026-10-07_{G1300}_{1000 + i}_1",
                    service_date=date(2026, 10, 7),
                    route_id=G1300,
                    station_id=BOARD_STATION_ID,
                    lead_time_min=lead,
                    reference_at=ref,
                    reference_basis="actual_arrival",
                    seats=3,
                    headway_min=5.0,
                    computable=True,
                    uncomputable_reason=None,
                    rule_version=CASE_FEATURE_RULE_VERSION,
                ),
                label=1 if i < zero_count else 0,
                label_grade="strict",
                label_rule_version=LABEL_RULE_VERSION,
                confirmed_at=ref + timedelta(minutes=lead),
            )
        )
    return cases


def _live_trips() -> tuple[Trip, Trip]:
    # 도착 예상 07:40 → 15분 전=07:25, 10분 전=07:30, 5분 전=07:35
    front = _trip("200", ((at(7, 15), 10, 8), (at(7, 20), 11, 6), (at(7, 25), 12, 2)))
    mine = _trip("100", ((at(7, 20), 10, 6), (at(7, 25), 11, 4), (at(7, 30), 12, 3)))
    return mine, front


def test_forecast_bus_computes_ok_not_yet_and_selects_latest_issued() -> None:
    mine, front = _live_trips()
    state = BusState(
        route_id=G1300,
        veh_id="100",
        station_id=BOARD_STATION_ID,
        source="arrival_1st",
        station_arrival_at=at(7, 40),
        arrival_estimate_source="predict_time_sec",
        current_seats=3,
        seats_updated_at=at(7, 31),
        trip=mine,
    )
    history = _history(24, 18, lead=10) + _history(15, 5, lead=15)

    forecasts = forecast_bus(
        state,
        now=at(7, 31, 20),
        rules=FORECAST_RULES,
        history=history,
        day_trips=(mine, front),
        target_station=TARGET,
    )

    assert [f.lead_time_min for f in forecasts] == [15, 10, 5]
    by_lead = {f.lead_time_min: f for f in forecasts}

    # 15분 전(07:25): 사례 15건(<20) → insufficient_cases
    assert by_lead[15].status == "insufficient_cases"
    assert by_lead[15].n == 15 and by_lead[15].k == 5
    assert by_lead[15].no_seat_probability is None
    assert by_lead[15].is_selected is False

    # 10분 전(07:30): 사례 24건 중 18건 0석 → ok, 0.75, 예비(pending), 선택됨
    assert by_lead[10].status == "ok"
    assert by_lead[10].no_seat_probability == 0.75
    assert by_lead[10].n == 24 and by_lead[10].k == 18
    assert by_lead[10].preliminary is True
    assert by_lead[10].is_selected is True

    # 5분 전(07:35): 아직 시점 전(now=07:31:20) → not_yet
    assert by_lead[5].status == "not_yet"
    assert by_lead[5].issued_at is None
    assert by_lead[5].is_selected is False


def test_forecast_bus_respects_publish_decisions() -> None:
    mine, front = _live_trips()
    state = BusState(
        route_id=G1300,
        veh_id="100",
        station_id=BOARD_STATION_ID,
        source="arrival_1st",
        station_arrival_at=at(7, 40),
        arrival_estimate_source="predict_time_sec",
        current_seats=3,
        seats_updated_at=at(7, 31),
        trip=mine,
    )
    history = _history(24, 18, lead=10) + _history(24, 12, lead=15)

    forecasts = forecast_bus(
        state,
        now=at(7, 31),
        rules=FORECAST_RULES,
        history=history,
        publish_decisions={10: "passed", 15: "failed"},
        day_trips=(mine, front),
        target_station=TARGET,
    )
    by_lead = {f.lead_time_min: f for f in forecasts}

    assert by_lead[10].status == "ok" and by_lead[10].preliminary is False
    assert by_lead[15].status == "not_validated" and by_lead[15].no_seat_probability is None


def test_forecast_bus_handles_stale_outside_hours_and_frozen_forecasts() -> None:
    mine, front = _live_trips()
    # stale
    stale_state = BusState(
        route_id=G1300,
        veh_id="100",
        station_id=BOARD_STATION_ID,
        source="arrival_1st",
        station_arrival_at=at(7, 40),
        arrival_estimate_source="predict_time_sec",
        current_seats=3,
        seats_updated_at=at(7, 29),  # now=07:31 → 120초 전 (> 60초)
        trip=mine,
    )
    stale_forecasts = forecast_bus(stale_state, now=at(7, 31), rules=FORECAST_RULES)
    assert {f.lead_time_min: f.status for f in stale_forecasts} == {
        15: "stale",
        10: "stale",
        5: "not_yet",
    }

    # outside_hours (09:05 도착)
    late_state = BusState(
        route_id=G1300,
        veh_id="100",
        station_id=BOARD_STATION_ID,
        source="arrival_1st",
        station_arrival_at=at(9, 5),
        arrival_estimate_source="predict_time_sec",
        current_seats=10,
        seats_updated_at=at(8, 50),
        trip=None,
    )
    late_forecasts = forecast_bus(late_state, now=at(8, 51), rules=FORECAST_RULES)
    assert all(f.status == "outside_hours" and f.issued_at is None for f in late_forecasts)

    # 이미 발급된 예보(existing_forecasts)는 재계산하지 않고 그대로 유지한다.
    frozen = Forecast(
        lead_time_min=15,
        status="ok",
        issued_at=at(7, 25),
        no_seat_probability=0.5,
        n=20,
        k=10,
        preliminary=True,
        input_seats=4,
        input_headway_min=5.0,
        is_selected=False,
        case_trip_keys=(),
    )
    kept = forecast_bus(
        stale_state,
        now=at(7, 31),
        rules=FORECAST_RULES,
        existing_forecasts={15: frozen},
        day_trips=(mine, front),
        target_station=TARGET,
    )
    assert next(f for f in kept if f.lead_time_min == 15).no_seat_probability == 0.5
