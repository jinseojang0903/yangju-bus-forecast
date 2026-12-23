"""LLM 5단계 출력 검증기 및 조건 변환 검증기 단위 테스트."""

import json

import pytest

from app.llm.validator import validate_explanation, validate_parsed_query
from app.repositories.fake import FakeRepository
from app.schemas.snapshot import SnapshotResponse


def _example_snapshot() -> SnapshotResponse:
    repo = FakeRepository()
    snap = repo.get_snapshot("235000392", "jamsil", "08:30")
    assert snap is not None
    return snap


def _payload(text: str, computed_at: str | None = None) -> str:
    snap = _example_snapshot()
    return json.dumps(
        {"computedAt": computed_at or snap.computed_at.isoformat(), "text": text},
        ensure_ascii=False,
    )


def test_valid_explanation_passes_all_five_checks() -> None:
    snap = _example_snapshot()
    raw = _payload(
        "G1300 버스는 비슷한 과거 운행 24회 중 18회가 0석이어서 75%로 위험 높음이에요. "
        "1306 버스는 25회 중 5회(20%)로 더 낮아 08:30 마감 안에 추천해요."
    )
    result = validate_explanation(raw, snap)

    assert result.passed is True
    assert result.text is not None
    assert result.checks == {
        "json_format": True,
        "values_match": True,
        "snapshot_time_match": True,
        "no_assertive_words": True,
        "max_three_sentences": True,
    }


def test_malformed_json_fails_json_format() -> None:
    snap = _example_snapshot()
    result = validate_explanation("not json", snap)
    assert result.passed is False
    assert result.checks["json_format"] is False

    missing_fields = validate_explanation(json.dumps({"text": "안녕"}), snap)
    assert missing_fields.passed is False
    assert missing_fields.checks["json_format"] is False


@pytest.mark.parametrize(
    "hallucinated_text",
    [
        "G1300 버스는 무좌석 확률 82%로 매우 높아요.",  # 없는 확률(82%)
        "비슷한 과거 운행 24회 중 19회가 0석이었어요.",  # 변조된 사례 수(24회 중 19회)
        "지금 잔여석이 99석 남아 있어요.",  # 없는 잔여석(99석)
        "07:55에 도착할 예정이에요.",  # 스냅샷에 없는 시각
        "1100 버스를 타는 것이 좋아요.",  # 스냅샷에 없는 노선
    ],
)
def test_hallucinated_values_fail_values_match(hallucinated_text: str) -> None:
    snap = _example_snapshot()
    result = validate_explanation(_payload(hallucinated_text), snap)

    assert result.passed is False
    assert result.checks["json_format"] is True
    assert result.checks["values_match"] is False


def test_mismatched_computed_at_fails_snapshot_time_match() -> None:
    snap = _example_snapshot()
    result = validate_explanation(
        _payload(
            "G1300 버스는 24회 중 18회가 0석이었어요.", computed_at="2026-10-07T07:00:00+09:00"
        ),
        snap,
    )
    assert result.passed is False
    assert result.checks["snapshot_time_match"] is False


@pytest.mark.parametrize(
    "assertive_text",
    [
        "1306 버스는 반드시 탈 수 있어요.",
        "1306 버스는 확실히 빈자리가 남아요.",
        "1306 버스 탑승을 보장해요.",
        "무조건 1306 버스를 타세요.",
    ],
)
def test_assertive_words_fail_check(assertive_text: str) -> None:
    snap = _example_snapshot()
    result = validate_explanation(_payload(assertive_text), snap)

    assert result.passed is False
    assert result.checks["no_assertive_words"] is False


def test_more_than_three_sentences_fails() -> None:
    snap = _example_snapshot()
    four_sentences = (
        "첫 번째 문장입니다. 두 번째 문장입니다. 세 번째 문장입니다. 네 번째 문장입니다."
    )
    result = validate_explanation(_payload(four_sentences), snap)

    assert result.passed is False
    assert result.checks["max_three_sentences"] is False


def test_validate_parsed_query_accepts_catalog_values_and_rejects_hallucinations() -> None:
    valid = validate_parsed_query(
        json.dumps(
            {
                "status": "parsed",
                "query": {"station": "235000392", "destination": "jamsil", "deadline": "08:30"},
                "message": "덕현초교에서 잠실행 08:30 마감으로 찾을까요?",
            }
        ),
        valid_station_ids={"235000392"},
        valid_destination_ids={"jamsil"},
    )
    assert valid.passed is True
    assert valid.status == "parsed"
    assert valid.query is not None and valid.query.deadline == "08:30"

    # 카탈로그에 없는 정류장 ID 거부
    unknown_station = validate_parsed_query(
        json.dumps(
            {
                "status": "parsed",
                "query": {"station": "999999999", "destination": "jamsil", "deadline": None},
                "message": "조건을 찾았어요.",
            }
        ),
        valid_station_ids={"235000392"},
        valid_destination_ids={"jamsil"},
    )
    assert unknown_station.passed is False
    assert unknown_station.checks["catalog_match"] is False

    # 잘못된 마감 형식 거부
    bad_deadline = validate_parsed_query(
        json.dumps(
            {
                "status": "parsed",
                "query": {"station": "235000392", "destination": "jamsil", "deadline": "25:99"},
                "message": "조건을 찾았어요.",
            }
        ),
        valid_station_ids={"235000392"},
        valid_destination_ids={"jamsil"},
    )
    assert bad_deadline.passed is False

    # need_more 는 일부 null 허용
    need_more = validate_parsed_query(
        json.dumps(
            {
                "status": "need_more",
                "query": {"station": "235000392", "destination": None, "deadline": None},
                "message": "목적지를 알려 주세요.",
            }
        ),
        valid_station_ids={"235000392"},
        valid_destination_ids={"jamsil"},
    )
    assert need_more.passed is True and need_more.status == "need_more"
