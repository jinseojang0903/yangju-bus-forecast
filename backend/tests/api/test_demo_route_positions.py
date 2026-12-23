"""데모 노선 지도 폴백(DEMO_ROUTE_MAP=true) 및 Vercel ASGI 진입점 검증 테스트."""

import importlib.util

from fastapi.testclient import TestClient

from app.core.config import REPO_ROOT
from app.core.gbis_catalog import BOARD_STATION_ID, ROUTE_1306, ROUTE_G1300
from tests.api.helpers import API, AppFactory, assert_error

G1300 = str(ROUTE_G1300.route_id)
R1306 = str(ROUTE_1306.route_id)


def test_demo_route_map_fallback_serves_g1300_and_1306_when_enabled(
    app_factory: AppFactory,
) -> None:
    # 기본(DEMO_ROUTE_MAP=false)은 수집 파일 없으면 404
    default_client = TestClient(app_factory(), raise_server_exceptions=False)
    assert_error(default_client.get(f"{API}/routes/{G1300}/positions"), 404, "NOT_FOUND")

    # DEMO_ROUTE_MAP=true 는 G1300·1306 모두 샘플 정류장·차량을 반환
    demo_client = TestClient(app_factory(demo_route_map=True), raise_server_exceptions=False)
    for route_id in (G1300, R1306):
        response = demo_client.get(f"{API}/routes/{route_id}/positions")
        assert response.status_code == 200
        body = response.json()
        assert body["routeId"] == route_id
        assert body["targetStationId"] == BOARD_STATION_ID
        assert any(s["isTarget"] for s in body["stations"])
        assert len(body["vehicles"]) >= 2


def test_vercel_api_entrypoint_loads_and_serves_demo_endpoints() -> None:
    entrypoint = REPO_ROOT / "api" / "index.py"
    spec = importlib.util.spec_from_file_location("vercel_api_index", entrypoint)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    client = TestClient(module.app)
    assert client.get(f"{API}/health").status_code == 200
    assert client.get(f"{API}/stations").status_code == 200
    assert client.get(f"{API}/reports/summary").status_code == 200
    assert client.get(f"{API}/routes/{G1300}/positions").status_code == 200
    assert client.get("/docs").status_code == 200
