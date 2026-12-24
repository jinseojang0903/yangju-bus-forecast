"""PostgreSQL 파생 테이블(trip·trip_label·segment_time·case_feature·eval_forecast) 적재기.

`bus_position` 원본 테이블을 읽어 `app/labeling`, `app/forecast`, `app/evaluation` 의 순수 함수를
재사용하고 결과를 PostgreSQL 에 멱등(UPSERT) 저장한다.

주의:
- 같은 날짜를 여러 번 실행해도 결과가 동일하다.
- `eval_forecast` 는 대상 날짜의 운행편을 전체 과거 이력(`case_feature` + `trip_label`)에 대해
  `confirmed_at < reference_at` 규칙으로 평가해 저장한다.
- 모든 SQL 은 고정 문자열 + 파라미터 바인딩만 사용한다.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from app.core.gbis_catalog import BOARD_STATION_ID, COLLECT_WINDOW, KST
from app.core.rules import (
    CASE_FEATURE_RULE_VERSION,
    FORECAST_RULES,
    LABEL_RULE_VERSION,
    RULES_VERSION,
    SEGMENT_TIME_RULE_VERSION,
)
from app.core.settings import SERVICE_HOURS
from app.evaluation.backtest import DEFAULT_GRADES, LabeledTrip, classify_trip, label_trips
from app.forecast.case_search import search_cases
from app.forecast.interfaces import CaseFeature, LabeledCase
from app.forecast.risk import no_seat_probability
from app.labeling.records import PositionRecord
from app.labeling.targets import TargetStop
from app.labeling.trips import build_trips
from app.loader.store import connect_kwargs
from app.pipeline.segment import SegmentScope, compute_segment_times


@dataclass(frozen=True)
class DayPipelineResult:
    day: date
    trips_upserted: int
    labels_upserted: int
    segments_upserted: int
    features_upserted: int
    evals_upserted: int


@dataclass(frozen=True)
class PipelineSummary:
    days: tuple[DayPipelineResult, ...]

    @property
    def trips_total(self) -> int:
        return sum(d.trips_upserted for d in self.days)

    @property
    def labels_total(self) -> int:
        return sum(d.labels_upserted for d in self.days)

    @property
    def segments_total(self) -> int:
        return sum(d.segments_upserted for d in self.days)

    @property
    def features_total(self) -> int:
        return sum(d.features_upserted for d in self.days)

    @property
    def evals_total(self) -> int:
        return sum(d.evals_upserted for d in self.days)


_UPSERT_TRIP = """
INSERT INTO public.trip (
    trip_key, service_date, route_id, veh_id, trip_index, plate_no,
    start_at, end_at, first_seq, last_seq, record_count,
    interval_secs, is_trial, is_holiday
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_key) DO UPDATE SET
    plate_no = EXCLUDED.plate_no,
    start_at = EXCLUDED.start_at,
    end_at = EXCLUDED.end_at,
    first_seq = EXCLUDED.first_seq,
    last_seq = EXCLUDED.last_seq,
    record_count = EXCLUDED.record_count,
    interval_secs = EXCLUDED.interval_secs,
    is_trial = EXCLUDED.is_trial,
    is_holiday = EXCLUDED.is_holiday
RETURNING trip_id
"""

_UPSERT_TRIP_LABEL = """
INSERT INTO public.trip_label (
    trip_id, station_id, target_seq, grade, label,
    last_seat, evidence_at, confirmed_at, reason, rule_version
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_id, station_id, rule_version) DO UPDATE SET
    target_seq = EXCLUDED.target_seq,
    grade = EXCLUDED.grade,
    label = EXCLUDED.label,
    last_seat = EXCLUDED.last_seat,
    evidence_at = EXCLUDED.evidence_at,
    confirmed_at = EXCLUDED.confirmed_at,
    reason = EXCLUDED.reason,
    computed_at = now()
"""

_UPSERT_SEGMENT_TIME = """
INSERT INTO public.segment_time (
    trip_id, route_id, service_date, time_bin,
    from_seq, from_station_id, to_seq, to_station_id,
    depart_at, arrive_at, duration_sec,
    is_trial, is_holiday, rule_version
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_id, from_seq, to_seq, rule_version) DO UPDATE SET
    time_bin = EXCLUDED.time_bin,
    depart_at = EXCLUDED.depart_at,
    arrive_at = EXCLUDED.arrive_at,
    duration_sec = EXCLUDED.duration_sec,
    is_trial = EXCLUDED.is_trial,
    is_holiday = EXCLUDED.is_holiday
"""

_UPSERT_CASE_FEATURE = """
INSERT INTO public.case_feature (
    trip_key, service_date, route_id, station_id, lead_time_min,
    reference_at, reference_basis, seats, headway_min,
    computable, uncomputable_reason, rule_version
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_key, station_id, lead_time_min, rule_version) DO UPDATE SET
    reference_at = EXCLUDED.reference_at,
    reference_basis = EXCLUDED.reference_basis,
    seats = EXCLUDED.seats,
    headway_min = EXCLUDED.headway_min,
    computable = EXCLUDED.computable,
    uncomputable_reason = EXCLUDED.uncomputable_reason,
    computed_at = now()
"""

_UPSERT_EVAL_FORECAST = """
INSERT INTO public.eval_forecast (
    trip_key, service_date, route_id, station_id, lead_time_min,
    issued_at, status, n, k, no_seat_probability, case_trip_keys,
    label, label_grade, rules_version, label_rule_version
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_key, station_id, lead_time_min, rules_version) DO UPDATE SET
    issued_at = EXCLUDED.issued_at,
    status = EXCLUDED.status,
    n = EXCLUDED.n,
    k = EXCLUDED.k,
    no_seat_probability = EXCLUDED.no_seat_probability,
    case_trip_keys = EXCLUDED.case_trip_keys,
    label = EXCLUDED.label,
    label_grade = EXCLUDED.label_grade,
    label_rule_version = EXCLUDED.label_rule_version,
    computed_at = now()
"""


def _to_kst(moment: datetime) -> datetime:
    return moment.astimezone(KST)


class PostgresPipelineBuilder:
    """PostgreSQL 의 `bus_position` 으로 파생 테이블을 계산·업서트한다."""

    def __init__(
        self,
        database_url: str,
        *,
        sslrootcert: Path | str | None = None,
        require_ssl: bool = True,
        station_id: str = BOARD_STATION_ID,
    ) -> None:
        self._database_url = database_url
        self._connect_kwargs = connect_kwargs(
            database_url,
            sslrootcert=str(sslrootcert) if sslrootcert is not None else None,
            require_ssl=require_ssl,
        )
        self._connect_kwargs["autocommit"] = False
        self._station_id = station_id

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._database_url, **self._connect_kwargs)

    def build_days(self, days: Sequence[date], *, include_eval: bool = True) -> PipelineSummary:
        """지정한 날짜들의 파생 테이블을 날짜순으로 계산·적재한다."""
        ordered_days = sorted(set(days))
        results: list[DayPipelineResult] = []
        with self._connect() as conn:
            target_stops = self._fetch_target_stops(conn)
            segment_scopes = self._fetch_segment_scopes(conn)
            route_ids = list(target_stops.keys())

            for day in ordered_days:
                with conn.transaction():
                    day_res = self._build_single_day(
                        conn,
                        day=day,
                        route_ids=route_ids,
                        target_stops=target_stops,
                        segment_scopes=segment_scopes,
                        include_eval=include_eval,
                    )
                results.append(day_res)
        return PipelineSummary(days=tuple(results))

    def _build_single_day(
        self,
        conn: psycopg.Connection[Any],
        *,
        day: date,
        route_ids: list[str],
        target_stops: dict[str, TargetStop],
        segment_scopes: dict[str, SegmentScope],
        include_eval: bool,
    ) -> DayPipelineResult:
        if not route_ids:
            return DayPipelineResult(day, 0, 0, 0, 0, 0)

        positions = self._fetch_day_positions(conn, route_ids, day)
        trips = build_trips(positions)
        if not trips:
            return DayPipelineResult(day, 0, 0, 0, 0, 0)

        labeled: list[LabeledTrip] = label_trips(trips, target_stops, rules=FORECAST_RULES)
        segments = compute_segment_times(
            trips, segment_scopes, rule_version=SEGMENT_TIME_RULE_VERSION
        )

        # 1) trip UPSERT → trip_key → trip_id 매핑 확보
        trip_id_by_key: dict[str, int] = {}
        with conn.cursor() as cur:
            for trip in trips:
                cur.execute(
                    _UPSERT_TRIP,
                    (
                        trip.trip_key,
                        trip.service_date,
                        trip.route_id,
                        trip.veh_id,
                        trip.trip_index,
                        trip.plate_no,
                        trip.start_at,
                        trip.end_at,
                        trip.records[0].station_seq,
                        trip.records[-1].station_seq,
                        len(trip.records),
                        list(trip.interval_secs),
                        trip.is_trial,
                        trip.is_holiday,
                    ),
                )
                row = cur.fetchone()
                if row is not None:
                    trip_id_by_key[trip.trip_key] = int(row[0])

            # 2) trip_label UPSERT
            labels_upserted = 0
            for lt in labeled:
                trip_id = trip_id_by_key.get(lt.label.trip_key)
                if trip_id is None:
                    continue
                stop = target_stops[lt.label.route_id]
                cur.execute(
                    _UPSERT_TRIP_LABEL,
                    (
                        trip_id,
                        lt.station_id,
                        stop.station_seq,
                        lt.label.grade.value,
                        lt.label.label,
                        lt.label.last_seat,
                        lt.label.last_seat_at,
                        lt.label.target_arrival_at,
                        lt.label.reason.value if lt.label.reason is not None else None,
                        LABEL_RULE_VERSION,
                    ),
                )
                labels_upserted += 1

            # 3) segment_time UPSERT
            segments_upserted = 0
            for seg in segments:
                trip_id = trip_id_by_key.get(seg.trip_key)
                if trip_id is None:
                    continue
                cur.execute(
                    _UPSERT_SEGMENT_TIME,
                    (
                        trip_id,
                        seg.route_id,
                        seg.service_date,
                        seg.time_bin,
                        seg.from_seq,
                        seg.from_station_id,
                        seg.to_seq,
                        seg.to_station_id,
                        seg.depart_at,
                        seg.arrive_at,
                        seg.duration_sec,
                        seg.is_trial,
                        seg.is_holiday,
                        seg.rule_version,
                    ),
                )
                segments_upserted += 1

            # 4) case_feature UPSERT
            features_upserted = 0
            for lt in labeled:
                for feat in lt.features:
                    cur.execute(
                        _UPSERT_CASE_FEATURE,
                        (
                            feat.trip_key,
                            feat.service_date,
                            feat.route_id,
                            feat.station_id,
                            feat.lead_time_min,
                            feat.reference_at,
                            feat.reference_basis,
                            feat.seats,
                            round(feat.headway_min, 2) if feat.headway_min is not None else None,
                            feat.computable,
                            (
                                feat.uncomputable_reason.value
                                if feat.uncomputable_reason is not None
                                else None
                            ),
                            CASE_FEATURE_RULE_VERSION,
                        ),
                    )
                    features_upserted += 1

        # 5) eval_forecast: 방금 넣은 case_feature·trip_label 포함 전체 이력으로 평가
        evals_upserted = 0
        if include_eval:
            history_by_key = self._fetch_labeled_history(conn, route_ids, up_to_day=day)
            evals_upserted = self._upsert_eval_forecasts(conn, labeled, history_by_key)

        return DayPipelineResult(
            day=day,
            trips_upserted=len(trip_id_by_key),
            labels_upserted=labels_upserted,
            segments_upserted=segments_upserted,
            features_upserted=features_upserted,
            evals_upserted=evals_upserted,
        )

    def _fetch_target_stops(self, conn: psycopg.Connection[Any]) -> dict[str, TargetStop]:
        sql = """
            SELECT r.route_id, r.route_name, rs.station_seq
            FROM public.route r
            JOIN public.route_station rs ON rs.route_id = r.route_id
            WHERE r.is_label_target = true AND rs.station_id = %s
            ORDER BY r.route_name
        """
        with conn.cursor() as cur:
            cur.execute(sql, (self._station_id,))
            rows = cur.fetchall()
        return {
            row[0]: TargetStop(
                route_id=row[0],
                route_name=row[1],
                station_id=self._station_id,
                station_seq=int(row[2]),
            )
            for row in rows
        }

    def _fetch_segment_scopes(self, conn: psycopg.Connection[Any]) -> dict[str, SegmentScope]:
        sql = """
            SELECT
                r.route_id,
                board_rs.station_seq,
                board_rs.station_id,
                turn_rs.station_seq,
                turn_rs.station_id
            FROM public.route r
            JOIN public.route_station board_rs
              ON board_rs.route_id = r.route_id
             AND board_rs.station_id = %s
            JOIN public.route_station turn_rs
              ON turn_rs.route_id = r.route_id
             AND turn_rs.is_turn_point = true
            WHERE r.is_label_target = true
              AND board_rs.station_seq < turn_rs.station_seq
        """
        with conn.cursor() as cur:
            cur.execute(sql, (self._station_id,))
            rows = cur.fetchall()
        scopes: dict[str, SegmentScope] = {}
        for row in rows:
            scope = SegmentScope(
                route_id=row[0],
                from_seq=int(row[1]),
                from_station_id=row[2],
                to_seq=int(row[3]),
                to_station_id=row[4],
            )
            if scope.is_allowed:
                scopes[scope.route_id] = scope
        return scopes

    @staticmethod
    def _fetch_day_positions(
        conn: psycopg.Connection[Any], route_ids: list[str], day: date
    ) -> list[PositionRecord]:
        day_start = datetime.combine(day, datetime.min.time(), tzinfo=KST)
        day_end = day_start + timedelta(days=1)
        sql = """
            SELECT
                collected_at, route_id, veh_id, plate_no, station_seq,
                station_id, state_cd, remain_seat_cnt, mode, interval_sec, is_holiday
            FROM public.bus_position
            WHERE route_id = ANY(%s)
              AND collected_at >= %s
              AND collected_at < %s
              AND veh_id IS NOT NULL
              AND station_seq IS NOT NULL
            ORDER BY collected_at, raw_poll_id, item_index
        """
        with conn.cursor() as cur:
            cur.execute(sql, (route_ids, day_start, day_end))
            rows = cur.fetchall()
        return [
            PositionRecord(
                collected_at=_to_kst(r[0]),
                route_id=r[1],
                veh_id=r[2],
                plate_no=r[3],
                station_seq=int(r[4]),
                station_id=r[5],
                state_cd=r[6],
                remain_seat_cnt=r[7],
                route_type_cd=None,
                mode=r[8] or "run",
                interval_sec=r[9],
                is_holiday=bool(r[10]),
            )
            for r in rows
        ]

    def _fetch_labeled_history(
        self, conn: psycopg.Connection[Any], route_ids: list[str], *, up_to_day: date
    ) -> dict[tuple[str, str, int], list[LabeledCase]]:
        sql = """
            SELECT
                cf.trip_key,
                cf.service_date,
                cf.route_id,
                cf.station_id,
                cf.lead_time_min,
                cf.reference_at,
                cf.reference_basis,
                cf.seats,
                cf.headway_min,
                cf.rule_version,
                tl.label,
                tl.grade,
                tl.rule_version,
                tl.confirmed_at
            FROM public.case_feature cf
            JOIN public.trip t ON t.trip_key = cf.trip_key
            JOIN public.trip_label tl
              ON tl.trip_id = t.trip_id
             AND tl.station_id = cf.station_id
             AND tl.rule_version = %s
            LEFT JOIN public.service_day sd ON sd.service_date = cf.service_date
            WHERE cf.station_id = %s
              AND cf.route_id = ANY(%s)
              AND cf.rule_version = %s
              AND cf.service_date <= %s
              AND cf.computable = true
              AND t.is_trial = false
              AND t.is_holiday = false
              AND COALESCE(sd.is_holiday, false) = false
              AND COALESCE(sd.operation_kind, 'regular') = 'regular'
              AND tl.grade IN ('strict', 'relaxed')
              AND tl.confirmed_at IS NOT NULL
        """
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    LABEL_RULE_VERSION,
                    self._station_id,
                    route_ids,
                    CASE_FEATURE_RULE_VERSION,
                    up_to_day,
                ),
            )
            rows = cur.fetchall()
        by_key: dict[tuple[str, str, int], list[LabeledCase]] = defaultdict(list)
        for r in rows:
            feature = CaseFeature(
                trip_key=r[0],
                service_date=r[1],
                route_id=r[2],
                station_id=r[3],
                lead_time_min=int(r[4]),
                reference_at=_to_kst(r[5]) if r[5] is not None else None,
                reference_basis=r[6],
                seats=r[7],
                headway_min=float(r[8]) if r[8] is not None else None,
                computable=True,
                uncomputable_reason=None,
                rule_version=r[9],
            )
            by_key[(r[2], r[3], int(r[4]))].append(
                LabeledCase(
                    feature=feature,
                    label=int(r[10]),
                    label_grade=r[11],
                    label_rule_version=r[12],
                    confirmed_at=_to_kst(r[13]),
                )
            )
        return by_key

    @staticmethod
    def _upsert_eval_forecasts(
        conn: psycopg.Connection[Any],
        labeled: Sequence[LabeledTrip],
        history_by_key: dict[tuple[str, str, int], list[LabeledCase]],
    ) -> int:
        count = 0
        with conn.cursor() as cur:
            for lt in labeled:
                exclusion = classify_trip(
                    lt.label,
                    grades=DEFAULT_GRADES,
                    hours=SERVICE_HOURS,
                    window=COLLECT_WINDOW,
                )
                if exclusion is not None:
                    continue
                for feature in lt.features:
                    candidates = history_by_key.get(
                        (feature.route_id, feature.station_id, feature.lead_time_min), ()
                    )
                    result = search_cases(feature, candidates, FORECAST_RULES)
                    stored_prob: float | None = None
                    if result.no_seat_probability is not None:
                        stored_prob, _ = no_seat_probability(result.k, result.n)
                    cur.execute(
                        _UPSERT_EVAL_FORECAST,
                        (
                            feature.trip_key,
                            feature.service_date,
                            feature.route_id,
                            feature.station_id,
                            feature.lead_time_min,
                            feature.reference_at,
                            result.status,
                            result.n,
                            result.k,
                            stored_prob,
                            list(result.case_trip_keys),
                            lt.label.label,
                            lt.label.grade.value,
                            RULES_VERSION,
                            LABEL_RULE_VERSION,
                        ),
                    )
                    count += 1
        return count
