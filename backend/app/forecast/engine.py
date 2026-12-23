"""실시간 버스 1대의 선행시간별 만차 위험 예보 계산(F03).

선행시간(15·10·5분)마다:
- 이미 낸 예보(existing_forecasts)가 있으면 재계산하지 않고 그대로 고정한다.
- 도착 예상이 없으면 missing_input, 예보 시간대(06:00~08:59) 밖이면 outside_hours.
- 도착 L분 전 시점이 아직 안 왔으면 not_yet(issued_at=None).
- 수집 데이터가 오래됐으면(STALE_AFTER_SEC 초과) stale.
- publish_decisions[L] == "failed" 이면 not_validated(확률 미제공).
- 그 밖은 compute_case_features(predicted_arrival) → search_cases 결과를 담고,
  select_lead_time 으로 화면 표시용 1건에 is_selected=True 를 표시한다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from app.core.api_policy import SERVICE_HOURS, STALE_AFTER_SEC, ServiceHours
from app.core.rules import ForecastRules
from app.forecast.case_features import compute_case_features
from app.forecast.case_search import search_cases
from app.forecast.interfaces import BusState, DecisionStatus, Forecast, LabeledCase
from app.forecast.lead_time import select_lead_time
from app.forecast.risk import no_seat_probability
from app.forecast.service_time import in_forecast_hours, is_stale
from app.labeling.targets import TargetStop
from app.labeling.trips import Trip


def _empty_forecast(
    lead_time_min: int,
    status: str,
    *,
    issued_at: datetime | None,
    preliminary: bool,
    input_seats: int | None = None,
    input_headway_min: float | None = None,
    n: int | None = None,
    k: int | None = None,
    case_trip_keys: tuple[str, ...] = (),
) -> Forecast:
    return Forecast(
        lead_time_min=lead_time_min,
        status=status,  # type: ignore[arg-type]
        issued_at=issued_at,
        no_seat_probability=None,
        n=n,
        k=k,
        preliminary=preliminary,
        input_seats=input_seats,
        input_headway_min=input_headway_min,
        is_selected=False,
        case_trip_keys=case_trip_keys,
    )


def forecast_bus(
    bus_state: BusState,
    now: datetime,
    rules: ForecastRules,
    *,
    history: Sequence[LabeledCase] = (),
    publish_decisions: Mapping[int, DecisionStatus] | None = None,
    day_trips: Sequence[Trip] = (),
    target_station: TargetStop | None = None,
    existing_forecasts: Mapping[int, Forecast] | None = None,
    hours: ServiceHours = SERVICE_HOURS,
    stale_after_sec: int = STALE_AFTER_SEC,
) -> list[Forecast]:
    """버스 한 대의 선행시간별 예보(내림차순: 15·10·5분, 항상 rules.lead_times_min 개수)."""
    if now.tzinfo is None:
        raise ValueError("now 는 시간대가 있어야 한다")

    decisions = publish_decisions or {}
    frozen = existing_forecasts or {}
    lead_times = sorted(rules.lead_times_min, reverse=True)

    drafts: list[Forecast] = []
    for lead in lead_times:
        prior = frozen.get(lead)
        if prior is not None and prior.status != "not_yet":
            drafts.append(replace(prior, is_selected=False))
            continue

        decision: DecisionStatus = decisions.get(lead, "pending")
        preliminary = decision != "passed"
        arrival_at = bus_state.station_arrival_at

        if arrival_at is None:
            drafts.append(
                _empty_forecast(lead, "missing_input", issued_at=None, preliminary=preliminary)
            )
            continue

        if not in_forecast_hours(arrival_at, hours):
            drafts.append(
                _empty_forecast(lead, "outside_hours", issued_at=None, preliminary=preliminary)
            )
            continue

        reference_at = arrival_at - timedelta(minutes=lead)
        if now < reference_at:
            drafts.append(_empty_forecast(lead, "not_yet", issued_at=None, preliminary=preliminary))
            continue

        if is_stale(now, bus_state.seats_updated_at, stale_after_sec):
            drafts.append(
                _empty_forecast(lead, "stale", issued_at=reference_at, preliminary=preliminary)
            )
            continue

        if decision == "failed":
            drafts.append(
                _empty_forecast(lead, "not_validated", issued_at=reference_at, preliminary=False)
            )
            continue

        if bus_state.trip is None or target_station is None:
            drafts.append(
                _empty_forecast(
                    lead,
                    "missing_input",
                    issued_at=reference_at,
                    preliminary=preliminary,
                    input_seats=bus_state.current_seats,
                )
            )
            continue

        feature = compute_case_features(
            bus_state.trip,
            target_station,
            lead,
            "predicted_arrival",
            day_trips=day_trips,
            predicted_arrival_at=arrival_at,
        )
        result = search_cases(feature, history, rules)
        if result.status == "ok":
            prob, _ = no_seat_probability(result.k, result.n)
            drafts.append(
                Forecast(
                    lead_time_min=lead,
                    status="ok",
                    issued_at=reference_at,
                    no_seat_probability=prob,
                    n=result.n,
                    k=result.k,
                    preliminary=preliminary,
                    input_seats=feature.seats,
                    input_headway_min=feature.headway_min,
                    is_selected=False,
                    case_trip_keys=result.case_trip_keys,
                )
            )
        elif result.status == "insufficient_cases":
            drafts.append(
                _empty_forecast(
                    lead,
                    "insufficient_cases",
                    issued_at=reference_at,
                    preliminary=preliminary,
                    input_seats=feature.seats,
                    input_headway_min=feature.headway_min,
                    n=result.n,
                    k=result.k,
                    case_trip_keys=result.case_trip_keys,
                )
            )
        else:
            drafts.append(
                _empty_forecast(
                    lead,
                    "missing_input",
                    issued_at=reference_at,
                    preliminary=preliminary,
                    input_seats=feature.seats,
                    input_headway_min=feature.headway_min,
                )
            )

    selected = select_lead_time(drafts, now)
    return [
        replace(item, is_selected=(selected is not None and item.lead_time_min == selected))
        for item in drafts
    ]
