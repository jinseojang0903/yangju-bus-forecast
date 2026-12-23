"""GET /api/v1/reports/summary API 및 저장소 단위 테스트(F10)."""

from fastapi.testclient import TestClient

from app.core.gbis_catalog import BOARD_STATION_ID
from app.core.rules import FORECAST_RULES, PUBLISH_CRITERIA, RULES_VERSION
from tests.api.helpers import API, AppFactory, assert_error

REPORTS_SUMMARY = f"{API}/reports/summary"


def test_report_summary_returns_time_bins_backtest_and_criteria(client: TestClient) -> None:
    response = client.get(REPORTS_SUMMARY)

    assert response.status_code == 200
    body = response.json()
    assert body["stationId"] == BOARD_STATION_ID
    assert body["rulesVersion"] == RULES_VERSION
    assert body["isSampleData"] is True
    assert body["periodStart"] <= body["periodEnd"]

    # 30분대 히트맵: 표본 20건 미만은 isLowSample=True
    time_bins = body["timeBins"]
    assert len(time_bins) >= 6
    assert any(b["isLowSample"] is True for b in time_bins)
    for item in time_bins:
        assert item["isLowSample"] == (item["confirmedTrips"] < FORECAST_RULES.min_cases_to_show)
        assert item["zeroSeatTrips"] <= item["confirmedTrips"] <= item["totalTrips"]

    # 백테스트 비교: 선행시간 5·10·15분 모두 포함, 방법 B 가 방법 A 보다 Brier 가 낮음
    backtest = body["backtest"]
    assert [row["leadTimeMin"] for row in backtest] == [5, 10, 15]
    for row in backtest:
        assert 0 <= row["probabilityCoverage"] <= 1
        assert row["caseMethod"]["brier"] < row["simpleMethod"]["brier"]
        assert row["caseMethod"]["recall"] > row["simpleMethod"]["recall"]

    criteria = body["publishCriteria"]
    assert criteria["fieldMatchMin"] == PUBLISH_CRITERIA.field_match_min
    assert criteria["calibrationErrorMaxPp"] == PUBLISH_CRITERIA.calibration_error_max_pp
    assert criteria["alertRecallMin"] == PUBLISH_CRITERIA.alert_recall_min
    assert criteria["alertPrecisionMin"] == PUBLISH_CRITERIA.alert_precision_min


def test_report_summary_rejects_post(client: TestClient) -> None:
    assert_error(client.post(REPORTS_SUMMARY), 405, "METHOD_NOT_ALLOWED")


def test_report_summary_without_db_when_fake_data_false_is_500(app_factory: AppFactory) -> None:
    client = TestClient(app_factory(fake_data=False), raise_server_exceptions=False)
    assert_error(client.get(REPORTS_SUMMARY), 500, "INTERNAL_ERROR")
