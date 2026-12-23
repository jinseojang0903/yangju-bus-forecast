"""무좌석 도착 현황 및 백테스트 요약 리포트 저장소(F10).

- `FakeReportRepository` (`FAKE_DATA=true`): 시연용 샘플 집계(`is_sample_data=True`).
- `PostgresReportRepository` (`FAKE_DATA=false`): `trip_label`·`eval_forecast` 실집계.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

import psycopg

from app.core.gbis_catalog import BOARD_STATION_ID, COLLECT_TARGET, KST, ROUTE_1306, ROUTE_G1300
from app.core.rules import (
    FORECAST_RULES,
    LABEL_RULE_VERSION,
    NO_SEAT_PROBABILITY_DECIMALS,
    PUBLISH_CRITERIA,
    RULES_VERSION,
)
from app.loader.store import connect_kwargs
from app.schemas.common import LeadTimeMin
from app.schemas.reports import (
    BacktestLeadComparison,
    MethodMetricsItem,
    PublishCriteriaSummary,
    ReportSummaryResponse,
    TimeBinNoSeatItem,
)

LOW_SAMPLE_MIN_TRIPS = FORECAST_RULES.min_cases_to_show  # 20건 미만 표본 부족


class ReportRepository(Protocol):
    def get_summary(self) -> ReportSummaryResponse: ...


def _ratio(num: float, den: int) -> float | None:
    if den <= 0:
        return None
    return round(num / den, NO_SEAT_PROBABILITY_DECIMALS)


def _metrics(tp: int, fn: int, fp: int, tn: int, brier: float | None) -> MethodMetricsItem:
    return MethodMetricsItem(
        tp=tp,
        fn=fn,
        fp=fp,
        tn=tn,
        precision=_ratio(tp, tp + fp),
        recall=_ratio(tp, tp + fn),
        brier=round(brier, 4) if brier is not None else None,
    )


def _publish_criteria_summary() -> PublishCriteriaSummary:
    return PublishCriteriaSummary(
        field_match_min=PUBLISH_CRITERIA.field_match_min,
        calibration_error_max_pp=PUBLISH_CRITERIA.calibration_error_max_pp,
        alert_recall_min=PUBLISH_CRITERIA.alert_recall_min,
        alert_precision_min=PUBLISH_CRITERIA.alert_precision_min,
    )


def _time_bin_item(
    route_id: str,
    route_name: str,
    time_bin: str,
    total_trips: int,
    confirmed_trips: int,
    zero_seat_trips: int,
) -> TimeBinNoSeatItem:
    unconfirmed = max(0, total_trips - confirmed_trips)
    return TimeBinNoSeatItem(
        route_id=route_id,
        route_name=route_name,
        time_bin=time_bin,
        total_trips=total_trips,
        confirmed_trips=confirmed_trips,
        zero_seat_trips=zero_seat_trips,
        zero_seat_rate=_ratio(zero_seat_trips, confirmed_trips),
        unconfirmed_rate=_ratio(unconfirmed, total_trips),
        is_low_sample=confirmed_trips < LOW_SAMPLE_MIN_TRIPS,
    )


class FakeReportRepository:
    """데모·시연용 리포트 요약(`is_sample_data=True`).

    기획안 별첨 9의 30분대 무좌석 현황(표본 20건 미만 회색 포함)과
    방법 A(단순 기준) vs 방법 B(유사 사례 검색) 백테스트 비교 구조를 그대로 시연한다.
    """

    def get_summary(self) -> ReportSummaryResponse:
        g1300_id = str(ROUTE_G1300.route_id)
        r1306_id = str(ROUTE_1306.route_id)

        time_bins = [
            _time_bin_item(g1300_id, "G1300", "06:00", 18, 16, 1),  # n<20 표본 부족 예시
            _time_bin_item(g1300_id, "G1300", "06:30", 28, 26, 6),
            _time_bin_item(g1300_id, "G1300", "07:00", 36, 34, 21),
            _time_bin_item(g1300_id, "G1300", "07:30", 38, 36, 29),
            _time_bin_item(g1300_id, "G1300", "08:00", 32, 30, 17),
            _time_bin_item(g1300_id, "G1300", "08:30", 24, 22, 5),
            _time_bin_item(r1306_id, "1306", "06:00", 14, 13, 0),  # n<20 표본 부족 예시
            _time_bin_item(r1306_id, "1306", "06:30", 22, 21, 1),
            _time_bin_item(r1306_id, "1306", "07:00", 26, 25, 4),
            _time_bin_item(r1306_id, "1306", "07:30", 28, 27, 7),
            _time_bin_item(r1306_id, "1306", "08:00", 24, 23, 4),
            _time_bin_item(r1306_id, "1306", "08:30", 20, 18, 1),  # n<20 표본 부족 예시
        ]

        # 방법 A(단순 기준: 그 시점 0석이면 경보) vs 방법 B(유사 사례 검색 70% 이상 경보)
        backtest = [
            BacktestLeadComparison(
                lead_time_min=5,
                route_name="G1300",
                targets=164,
                probability_coverage=0.8902,
                case_method=_metrics(tp=64, fn=11, fp=10, tn=61, brier=0.118),
                simple_method=_metrics(tp=41, fn=34, fp=6, tn=65, brier=0.274),
                baseline_brier=0.249,
            ),
            BacktestLeadComparison(
                lead_time_min=10,
                route_name="G1300",
                targets=164,
                probability_coverage=0.8415,
                case_method=_metrics(tp=59, fn=13, fp=12, tn=54, brier=0.142),
                simple_method=_metrics(tp=24, fn=48, fp=4, tn=62, brier=0.377),
                baseline_brier=0.249,
            ),
            BacktestLeadComparison(
                lead_time_min=15,
                route_name="G1300",
                targets=164,
                probability_coverage=0.7683,
                case_method=_metrics(tp=48, fn=17, fp=13, tn=48, brier=0.171),
                simple_method=_metrics(tp=12, fn=53, fp=3, tn=58, brier=0.444),
                baseline_brier=0.249,
            ),
        ]

        return ReportSummaryResponse(
            station_id=BOARD_STATION_ID,
            station_name="덕현초교.덕고개",
            rules_version=RULES_VERSION,
            is_sample_data=True,
            period_start=date(2026, 10, 8),
            period_end=date(2026, 10, 21),
            time_bins=time_bins,
            backtest=backtest,
            publish_criteria=_publish_criteria_summary(),
        )


class PostgresReportRepository:
    """PostgreSQL `trip_label`·`eval_forecast` 기반 실측 리포트 저장소."""

    def __init__(
        self,
        database_url: str,
        *,
        sslrootcert: Path | str | None = None,
        require_ssl: bool = True,
    ) -> None:
        self._database_url = database_url
        self._connect_kwargs = connect_kwargs(
            database_url, sslrootcert=sslrootcert, require_ssl=require_ssl
        )

    def get_summary(self) -> ReportSummaryResponse:
        today = datetime.now(KST).date()
        with psycopg.connect(self._database_url, **self._connect_kwargs) as conn:
            station_name = self._fetch_station_name(conn)
            period_start, period_end = self._fetch_period(conn, today)
            time_bins = self._fetch_time_bins(conn)
            backtest = self._fetch_backtest(conn)

        return ReportSummaryResponse(
            station_id=BOARD_STATION_ID,
            station_name=station_name,
            rules_version=RULES_VERSION,
            is_sample_data=False,
            period_start=period_start,
            period_end=period_end,
            time_bins=time_bins,
            backtest=backtest,
            publish_criteria=_publish_criteria_summary(),
        )

    @staticmethod
    def _fetch_station_name(conn: psycopg.Connection[Any]) -> str:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT station_name FROM public.station WHERE station_id = %s",
                (BOARD_STATION_ID,),
            )
            row = cur.fetchone()
        return row[0] if row is not None else COLLECT_TARGET.board_station_name

    @staticmethod
    def _fetch_period(conn: psycopg.Connection[Any], fallback: date) -> tuple[date, date]:
        sql = """
            SELECT min(t.service_date), max(t.service_date)
            FROM public.trip t
            JOIN public.trip_label tl ON tl.trip_id = t.trip_id
            WHERE tl.station_id = %s AND tl.rule_version = %s
              AND t.is_trial = false AND t.is_holiday = false
        """
        with conn.cursor() as cur:
            cur.execute(sql, (BOARD_STATION_ID, LABEL_RULE_VERSION))
            row = cur.fetchone()
        if row is None or row[0] is None or row[1] is None:
            return fallback, fallback
        return row[0], row[1]

    @staticmethod
    def _fetch_time_bins(conn: psycopg.Connection[Any]) -> list[TimeBinNoSeatItem]:
        sql = """
            SELECT
                t.route_id,
                r.route_name,
                to_char(
                    date_trunc('hour', tl.confirmed_at AT TIME ZONE 'Asia/Seoul')
                    + CASE
                        WHEN extract(minute FROM tl.confirmed_at AT TIME ZONE 'Asia/Seoul') >= 30
                        THEN interval '30 minutes'
                        ELSE interval '0 minutes'
                      END,
                    'HH24:MI'
                ) AS time_bin,
                count(*) AS total_trips,
                count(*) FILTER (WHERE tl.grade IN ('strict', 'relaxed')) AS confirmed_trips,
                count(*) FILTER (WHERE tl.label = 1) AS zero_seat_trips
            FROM public.trip_label tl
            JOIN public.trip t ON t.trip_id = tl.trip_id
            JOIN public.route r ON r.route_id = t.route_id
            WHERE tl.station_id = %s
              AND tl.rule_version = %s
              AND tl.confirmed_at IS NOT NULL
              AND t.is_trial = false
              AND t.is_holiday = false
            GROUP BY t.route_id, r.route_name, time_bin
            ORDER BY r.route_name, time_bin
        """
        with conn.cursor() as cur:
            cur.execute(sql, (BOARD_STATION_ID, LABEL_RULE_VERSION))
            rows = cur.fetchall()
        return [_time_bin_item(r[0], r[1], r[2], int(r[3]), int(r[4]), int(r[5])) for r in rows]

    @staticmethod
    def _fetch_backtest(conn: psycopg.Connection[Any]) -> list[BacktestLeadComparison]:
        sql = """
            SELECT
                ef.lead_time_min,
                r.route_name,
                count(*) AS targets,
                count(*) FILTER (WHERE ef.status = 'ok') AS ok_count,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND ef.no_seat_probability >= %s AND ef.label = 1
                ) AS case_tp,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND ef.no_seat_probability < %s AND ef.label = 1
                ) AS case_fn,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND ef.no_seat_probability >= %s AND ef.label = 0
                ) AS case_fp,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND ef.no_seat_probability < %s AND ef.label = 0
                ) AS case_tn,
                avg(power(ef.no_seat_probability - ef.label, 2))
                    FILTER (WHERE ef.status = 'ok' AND ef.label IS NOT NULL) AS case_brier,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND cf.seats = 0 AND ef.label = 1
                ) AS simple_tp,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND cf.seats > 0 AND ef.label = 1
                ) AS simple_fn,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND cf.seats = 0 AND ef.label = 0
                ) AS simple_fp,
                count(*) FILTER (
                    WHERE ef.status = 'ok' AND cf.seats > 0 AND ef.label = 0
                ) AS simple_tn,
                avg(power((CASE WHEN cf.seats = 0 THEN 1.0 ELSE 0.0 END) - ef.label, 2))
                    FILTER (
                        WHERE ef.status = 'ok' AND cf.seats IS NOT NULL AND ef.label IS NOT NULL
                    ) AS simple_brier,
                avg(ef.label::float)
                    FILTER (WHERE ef.status = 'ok' AND ef.label IS NOT NULL) AS zero_rate
            FROM public.eval_forecast ef
            JOIN public.route r ON r.route_id = ef.route_id
            LEFT JOIN public.case_feature cf
              ON cf.trip_key = ef.trip_key
             AND cf.station_id = ef.station_id
             AND cf.lead_time_min = ef.lead_time_min
            WHERE ef.station_id = %s AND ef.rules_version = %s
            GROUP BY ef.lead_time_min, r.route_name
            ORDER BY ef.lead_time_min, r.route_name
        """
        threshold = PUBLISH_CRITERIA.alert_probability_min
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (threshold, threshold, threshold, threshold, BOARD_STATION_ID, RULES_VERSION),
            )
            rows = cur.fetchall()

        results: list[BacktestLeadComparison] = []
        for r in rows:
            lead: LeadTimeMin = int(r[0])  # type: ignore[assignment]
            targets = int(r[2])
            ok_count = int(r[3])
            zero_rate = float(r[14]) if r[14] is not None else None
            baseline = round(zero_rate * (1 - zero_rate), 4) if zero_rate is not None else None
            results.append(
                BacktestLeadComparison(
                    lead_time_min=lead,
                    route_name=r[1],
                    targets=targets,
                    probability_coverage=_ratio(ok_count, targets),
                    case_method=_metrics(
                        int(r[4]),
                        int(r[5]),
                        int(r[6]),
                        int(r[7]),
                        float(r[8]) if r[8] is not None else None,
                    ),
                    simple_method=_metrics(
                        int(r[9]),
                        int(r[10]),
                        int(r[11]),
                        int(r[12]),
                        float(r[13]) if r[13] is not None else None,
                    ),
                    baseline_brier=baseline,
                )
            )
        return results
