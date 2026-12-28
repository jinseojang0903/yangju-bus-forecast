"""날짜별 파생 테이블 상태와 다시 계산할지 판단(순수 함수. DB·시계를 읽지 않는다)."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class DayStatus:
    """위치 기록이 있는 하루의 계산 상태(PostgresPipelineBuilder.fetch_day_statuses 한 행)."""

    day: date
    newest_position_at: datetime  # 운행편 계산에 쓰는 위치 기록 중 가장 늦은 시각
    newest_trip_end_at: datetime | None  # 저장된 운행편의 마지막 기록 시각. 운행편이 없으면 None
    labeled_at: datetime | None  # 지금 규칙 버전의 정답 라벨을 마지막으로 계산한 시각
    evaluated_at: datetime | None  # 지금 규칙 버전의 평가를 마지막으로 계산한 시각
    has_eval_targets: bool  # 저장된 라벨 중 평가 대상(backtest.classify_trip)이 있는가

    @property
    def needs_build(self) -> bool:
        """계산한 적이 없거나, 계산한 뒤에 더 늦은 위치 기록이 들어왔으면 True."""
        if self.newest_trip_end_at is None or self.labeled_at is None:
            return True
        return self.newest_position_at > self.newest_trip_end_at

    def needs_eval(self, latest_labeled_at: datetime | None) -> bool:
        """평가 대상이 있는데 평가가 없거나, 평가에 쓴 사례보다 새 라벨이 있으면 True.

        평가는 그날까지의 사례를 모두 쓴다. latest_labeled_at 은 이보다 앞선 날짜들의 라벨을
        마지막으로 계산한 시각이다. 평가 대상이 없는 날(공휴일 등)은 항상 False 다.
        """
        if not self.has_eval_targets:
            return False
        if self.evaluated_at is None:
            return True
        labeled_times = [t for t in (self.labeled_at, latest_labeled_at) if t is not None]
        return any(self.evaluated_at < labeled_at for labeled_at in labeled_times)
