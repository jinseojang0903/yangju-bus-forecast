"""이 도구가 옮겨 적은 값과 열 이름이 서비스 코드·SQL 과 같은지 확인한다."""

import ast
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from model_selection import protocol
from model_selection.dataset import REQUIRED_COLUMNS

PROJECT_ROOT = Path(__file__).parents[1]
BACKEND_APP = PROJECT_ROOT.parents[1] / "backend" / "app"


@pytest.fixture(scope="module")
def service_rules():
    spec = importlib.util.spec_from_file_location(
        "service_rules", BACKEND_APP / "core" / "rules.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass 가 모듈을 이름으로 찾는다
    spec.loader.exec_module(module)
    yield module
    del sys.modules[spec.name]


def test_protocol_matches_service_rules(service_rules):
    criteria = service_rules.PUBLISH_CRITERIA
    assert protocol.LEAD_TIMES_MIN == service_rules.FORECAST_RULES.lead_times_min
    assert protocol.ALERT_PROBABILITY_MIN == criteria.alert_probability_min
    assert protocol.CALIBRATION_ERROR_MAX * 100 == pytest.approx(criteria.calibration_error_max_pp)
    assert set(protocol.ROUTE_NAMES) == set(service_rules.TARGET_STATION_SEQ_BY_ROUTE_NAME)


def test_backtest_csv_has_every_required_column():
    source = (BACKEND_APP / "evaluation" / "report.py").read_text(encoding="utf-8")
    columns = next(
        ast.literal_eval(node.value)
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and node.targets[0].id == "CSV_COLUMNS"
    )
    assert set(REQUIRED_COLUMNS) <= set(columns)


def test_export_sql_returns_required_columns_with_current_versions(service_rules):
    sql = (PROJECT_ROOT / "export.sql").read_text(encoding="utf-8")
    selected = sql[sql.index("SELECT") : sql.index("FROM public.eval_forecast")]
    columns = set(re.findall(r"(\w+),?$", selected, flags=re.MULTILINE))
    assert set(REQUIRED_COLUMNS) <= columns
    for version in (
        service_rules.RULES_VERSION,
        service_rules.LABEL_RULE_VERSION,
        service_rules.CASE_FEATURE_RULE_VERSION,
    ):
        assert f"'{version}'" in sql
