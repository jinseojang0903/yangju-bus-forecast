"""Guardrailed LLM 설명·조건 변환기·클라이언트 및 FastAPI 통합 테스트."""

import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_llm_client, get_now
from app.core.gbis_catalog import KST
from app.llm.client import (
    DailyQuotaTracker,
    LlmProviderError,
    LlmRawResponse,
    LlmTimeoutError,
    OpenAICompatibleLlmClient,
)
from app.llm.explainer import FALLBACK_EXPLANATION_TEXT, SnapshotExplainer
from app.llm.query_parser import UNAVAILABLE_MESSAGE, LlmQueryParser
from app.main import create_app
from app.repositories.fake import FakeRepository
from tests.api.helpers import API, DESTINATION, FIXED_NOW, STATION, make_settings


class StubLlmClient:
    def __init__(self, outcome: LlmRawResponse | Exception) -> None:
        self._outcome = outcome
        self.calls = 0

    def complete_json(
        self, system_prompt: str, user_prompt: str, *, timeout_sec: float = 3.0
    ) -> LlmRawResponse:
        self.calls += 1
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


class MemoryLogStore:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def save_llm_log(
        self,
        *,
        kind: str,
        forecast_group_id: UUID | None,
        model: str | None,
        latency_ms: int | None,
        checks: Mapping[str, bool] | None,
        is_fallback: bool,
        fallback_reason: str | None,
        error_code: str | None = None,
        query_hmac: str | None = None,
    ) -> None:
        self.records.append(
            {
                "kind": kind,
                "forecast_group_id": forecast_group_id,
                "model": model,
                "latency_ms": latency_ms,
                "checks": dict(checks) if checks is not None else None,
                "is_fallback": is_fallback,
                "fallback_reason": fallback_reason,
                "error_code": error_code,
                "query_hmac": query_hmac,
            }
        )


def _snapshot():
    snap = FakeRepository().get_snapshot(STATION, DESTINATION, "08:30")
    assert snap is not None
    return snap


def test_explainer_returns_llm_text_when_all_checks_pass() -> None:
    snap = _snapshot()
    logs = MemoryLogStore()
    client = StubLlmClient(
        LlmRawResponse(
            text=json.dumps(
                {
                    "computedAt": snap.computed_at.isoformat(),
                    "text": "G1300 버스는 24회 중 18회(75%)로 위험 높음이에요. "
                    "1306 버스는 25회 중 5회(20%)로 더 낮아 추천해요.",
                },
                ensure_ascii=False,
            ),
            model="gpt-4o-mini",
            latency_ms=420,
        )
    )
    explainer = SnapshotExplainer(client, log_store=logs)

    res = explainer.explain(snap, FIXED_NOW)

    assert res.source == "llm"
    assert res.fallback_reason is None
    assert "G1300" in res.text
    assert len(logs.records) == 1
    assert logs.records[0]["is_fallback"] is False
    assert all(logs.records[0]["checks"].values())


@pytest.mark.parametrize(
    ("outcome", "expected_reason"),
    [
        (LlmTimeoutError("timeout"), "timeout"),
        (LlmProviderError("http_503"), "error"),
        (
            LlmRawResponse(
                text='{"computedAt":"2026-10-07T07:31:20+09:00","text":"반드시 타세요"}',
                model="m",
                latency_ms=200,
            ),
            "check_failed",
        ),
        (
            LlmRawResponse(
                text='{"computedAt":"2026-10-07T07:31:20+09:00","text":"G1300 버스입니다."}',
                model="m",
                latency_ms=3500,  # 3초 초과
            ),
            "timeout",
        ),
    ],
)
def test_explainer_falls_back_safely(outcome: Any, expected_reason: str) -> None:
    snap = _snapshot()
    logs = MemoryLogStore()
    res = SnapshotExplainer(StubLlmClient(outcome), log_store=logs).explain(snap, FIXED_NOW)

    assert res.source == "fallback"
    assert res.fallback_reason == expected_reason
    assert res.text == FALLBACK_EXPLANATION_TEXT
    assert logs.records[0]["is_fallback"] is True
    assert logs.records[0]["fallback_reason"] == expected_reason


def test_daily_quota_enforces_limit_and_resets_next_kst_day() -> None:
    quota = DailyQuotaTracker(daily_limit=2)
    snap = _snapshot()
    client = StubLlmClient(
        LlmRawResponse(
            text=json.dumps(
                {"computedAt": snap.computed_at.isoformat(), "text": "G1300 안내예요."}
            ),
            model="m",
            latency_ms=100,
        )
    )
    explainer = SnapshotExplainer(client, quota=quota)

    assert explainer.explain(snap, FIXED_NOW).source == "llm"
    assert explainer.explain(snap, FIXED_NOW).source == "llm"
    blocked = explainer.explain(snap, FIXED_NOW)
    assert blocked.source == "fallback" and blocked.fallback_reason == "daily_limit"
    assert client.calls == 2

    next_day = datetime(2026, 10, 8, 6, 0, tzinfo=KST)
    assert explainer.explain(snap, next_day).source == "llm"


def test_query_parser_logs_hmac_only_and_falls_back_on_hallucination() -> None:
    logs = MemoryLogStore()
    bad_client = StubLlmClient(
        LlmRawResponse(
            text=json.dumps(
                {
                    "status": "parsed",
                    "query": {"station": "999999999", "destination": "jamsil", "deadline": "08:30"},
                    "message": "찾았어요.",
                }
            ),
            model="m",
            latency_ms=150,
        )
    )
    parser = LlmQueryParser(
        bad_client,
        stations=[{"stationId": STATION, "name": "덕현초교.덕고개"}],
        destinations=[{"destinationId": DESTINATION, "name": "잠실"}],
        log_store=logs,
        query_hmac_key="test-hmac-secret",
    )
    res = parser.parse("덕현초교에서 잠실 8시 반까지", FIXED_NOW)

    assert res.status == "unavailable"
    assert res.fallback_reason == "check_failed"
    assert res.message == UNAVAILABLE_MESSAGE
    assert logs.records[0]["query_hmac"] is not None
    assert len(logs.records[0]["query_hmac"]) == 64
    assert "덕현초교" not in str(logs.records[0])


def test_openai_compatible_client_parses_response_and_handles_timeout() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": '{"text":"ok"}'}}],
            },
        )

    client = OpenAICompatibleLlmClient(
        api_key="sk-test",
        http=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    raw = client.complete_json("sys", "usr", timeout_sec=3.0)
    assert raw.text == '{"text":"ok"}' and raw.model == "gpt-4o-mini"

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    slow_client = OpenAICompatibleLlmClient(
        api_key="sk-test",
        http=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(LlmTimeoutError):
        slow_client.complete_json("sys", "usr", timeout_sec=3.0)


def test_api_endpoints_use_guardrailed_llm_when_enabled(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path))
    app.dependency_overrides[get_now] = lambda: FIXED_NOW
    snap = _snapshot()
    valid_explanation = StubLlmClient(
        LlmRawResponse(
            text=json.dumps(
                {
                    "computedAt": snap.computed_at.isoformat(),
                    "text": "G1300 버스는 24회 중 18회(75%)로 위험 높음이에요.",
                },
                ensure_ascii=False,
            ),
            model="gpt-4o-mini",
            latency_ms=300,
        )
    )
    app.dependency_overrides[get_llm_client] = lambda: valid_explanation
    client = TestClient(app)

    exp_res = client.get(f"{API}/snapshot/{snap.snapshot_id}/explanation")
    assert exp_res.status_code == 200
    assert exp_res.json()["source"] == "llm"
    assert exp_res.json()["fallbackReason"] is None

    valid_parse = StubLlmClient(
        LlmRawResponse(
            text=json.dumps(
                {
                    "status": "parsed",
                    "query": {"station": STATION, "destination": DESTINATION, "deadline": "08:30"},
                    "message": "덕현초교에서 잠실행 08:30 마감으로 찾을까요?",
                },
                ensure_ascii=False,
            ),
            model="gpt-4o-mini",
            latency_ms=250,
        )
    )
    app.dependency_overrides[get_llm_client] = lambda: valid_parse
    parse_res = client.post(f"{API}/parse-query", json={"text": "8시 반까지 잠실 가야 해요"})
    assert parse_res.status_code == 200
    assert parse_res.json()["status"] == "parsed"
    assert parse_res.json()["query"] == {
        "station": STATION,
        "destination": DESTINATION,
        "deadline": "08:30",
    }
