"""GET /reports/summary 응답 모델(F10: 30분대별 무좌석 도착 현황 + 백테스트 성능 비교)."""

from datetime import date

from pydantic import Field

from app.schemas.common import ApiModel, LeadTimeMin


class TimeBinNoSeatItem(ApiModel):
    route_id: str
    route_name: str
    time_bin: str  # "06:00", "06:30", ..., "08:30"
    total_trips: int = Field(ge=0)
    confirmed_trips: int = Field(ge=0)
    zero_seat_trips: int = Field(ge=0)
    zero_seat_rate: float | None = Field(ge=0, le=1)
    unconfirmed_rate: float | None = Field(ge=0, le=1)
    # 유효 관측 운행이 20건 미만이면 회색(표본 부족) 표시(기획안 별첨 9).
    is_low_sample: bool


class MethodMetricsItem(ApiModel):
    tp: int = Field(ge=0)
    fn: int = Field(ge=0)
    fp: int = Field(ge=0)
    tn: int = Field(ge=0)
    precision: float | None = Field(ge=0, le=1)
    recall: float | None = Field(ge=0, le=1)
    brier: float | None = Field(ge=0, le=1)


class BacktestLeadComparison(ApiModel):
    lead_time_min: LeadTimeMin
    route_name: str
    targets: int = Field(ge=0)
    # 근거 20건 이상으로 확률을 제공한 비율(기획안 별첨 6 '확률 제공률').
    probability_coverage: float | None = Field(ge=0, le=1)
    case_method: MethodMetricsItem
    simple_method: MethodMetricsItem
    baseline_brier: float | None = Field(ge=0, le=1)


class PublishCriteriaSummary(ApiModel):
    field_match_min: float = Field(ge=0, le=1)
    calibration_error_max_pp: float = Field(ge=0)
    alert_recall_min: float = Field(ge=0, le=1)
    alert_precision_min: float = Field(ge=0, le=1)


class ReportSummaryResponse(ApiModel):
    station_id: str
    station_name: str
    rules_version: str
    is_sample_data: bool
    period_start: date
    period_end: date
    time_bins: list[TimeBinNoSeatItem]
    backtest: list[BacktestLeadComparison]
    publish_criteria: PublishCriteriaSummary
