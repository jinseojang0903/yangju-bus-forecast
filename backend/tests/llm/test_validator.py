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


@pytest.mark.parametrize(
    "wrong_text",
    [
        # 숫자는 모두 스냅샷에 있지만 다른 노선의 값이다
        "G1300 버스는 20%로 위험이 낮고 1306 버스는 75%로 위험이 높아요.",
        "1306 버스는 24회 중 18회가 0석이었어요.",
        "1306 버스는 G1300보다 75%로 높아요.",
        "1306 버스는 지금 3석 남아 있어요.",
        "1306 버스는 07:38에 정류장에 도착해요.",
        "G1300과 1306은 위험이 높아요.",
        # 위험 방향이나 추천이 반대다
        "G1300 버스는 위험이 낮으니 여유가 있어요.",
        "G1300 버스는 빈자리가 있을 가능성이 높아요.",
        "G1300 버스는 위험이 높지 않아요.",
        "G1300 버스는 1306보다 위험이 더 낮아요.",
        "1306 대신 G1300 버스를 추천해요.",
        "G1300 버스를 타는 것이 좋아요.",
        "1306 버스는 추천하지 않아요.",
        "1306 버스가 G1300보다 먼저 도착해요.",
        # 다른 표기로 쓴 틀린 값
        "G1300 버스의 무좌석 확률은 95퍼센트예요.",
        "G1300 버스의 무좌석 확률은 구십오 퍼센트예요.",
        "G1300 버스의 무좌석 확률은 ９５％예요.",
        "G1300 버스는 9시 47분에 도착해요.",
        "G1300 버스는 아홉 시에 도착해요.",
        "G1300 버스는 오후 07:38에 도착해요.",
        "G1300 버스는 43분 뒤에 도착해요.",
        "G1300 버스는 비슷한 운행 500건을 근거로 했어요.",
        "G1300 버스는 10대 중 7대꼴로 자리가 없어요.",
        # 시각은 맞지만 뜻이 다르다
        "G1300 버스는 07:31에 도착해요.",
        "G1300 버스는 07:38에 잠실에 도착해요.",
        "G1300 버스는 07:31:55 기준이에요.",
        # 화면에 보이는 예보(10분 전)가 아닌 값
        "G1300 버스는 26회 중 16회가 0석이었어요.",
        "G1300 버스는 도착 5분 전 예보로 75%예요.",
        # 마감 판단이 반대다
        "1306 버스는 08:30 마감을 넘겨요.",
        "마감 안에 도착하는 버스가 없어요.",
        # 스냅샷에 없는 장소·원인·수량
        "양주역에서 타시면 돼요.",
        "강남행 G1300 버스예요.",
        "G1300 버스는 사고로 늦어지고 있어요.",
        "G1300 버스는 거의 매번 0석이었어요.",
        "두 버스 모두 위험이 낮아요.",
        # 어느 버스인지 말하지 않았다
        "비슷한 과거 운행 24회 중 18회가 0석이었어요.",
        "G1300 버스는 75%예요. 다른 버스는 20%예요.",
        # 계산된 확률이 있는데 없다고 했다
        "G1300 버스는 사례가 부족해 확률을 제공하지 않아요.",
        # 부정문으로 뜻을 뒤집었다
        "G1300 버스는 위험이 높은 편은 아니에요.",
        "G1300 버스는 위험이 안 높아요.",
        "1306 버스는 08:30 마감 안에 도착하지 않아요.",
        "1306 버스는 추천 대상이 아니에요.",
        # '높다·낮다·추천' 대신 다른 말로 반대되는 주장을 했다
        "G1300 버스는 08:30 마감 안에 도착하기 어려워요.",
        "G1300 버스는 앉아 갈 확률이 75%예요.",
        "G1300 버스는 자리가 남을 가능성이 75%예요.",
        "G1300 버스는 마감 안에 도착할 확률이 75%예요.",
        "G1300 버스는 24회 중 18회가 여유 있었어요.",
        "G1300 버스는 0석 가능성이 적어요.",
        "1306 버스는 0석 가능성이 커요.",
        "G1300 버스를 선택하세요.",
        "G1300 버스를 타시면 돼요.",
        "G1300 버스를 타면 돼요.",
        "G1300 버스는 쾌적해요.",
        "1306 버스는 서두르셔야 해요.",
        "G1300 버스는 위험이 높아요. 1306 버스도 마찬가지예요.",
        "1306 버스도 G1300과 비슷한 수준이에요.",
        # 지금 좌석(3석, 14석)이 아닌 값
        "1306 버스는 0석 남았어요.",
        "1306 버스는 0석이에요.",
        "1306 버스는 만차예요.",
        "1306 버스는 만차로 도착해요.",
        "G1300 버스는 4석 남아 있어요.",
        # 수량을 한글이나 모호한 말로 썼다
        "G1300 버스는 네 번 중 한 번만 0석이었어요.",
        "G1300 버스는 비슷한 사례가 모두 0석이었어요.",
        "G1300과 1306은 각각 20%, 75%예요.",
        # 도착 순서와 도착 장소가 다르다
        "1306보다 G1300이 위험은 높지만 1306이 먼저 와요.",
        "1306 버스가 먼저예요.",
        "G1300 버스는 08:21에 와요.",
        "G1300 버스는 다음 차예요.",
        "G1300 버스는 내일 도착해요.",
        "강남으로 가는 G1300 버스예요.",
        "1306 버스는 강변에 도착해요.",
        # 확률·사례 수를 '좌석이 있을' 값처럼 바꿔 말했다
        "G1300 버스는 좌석 확률이 75%예요.",
        "G1300은 잔여석 확률이 75%예요.",
        "G1300은 24회 중 18회가 잔여석 상태로 도착했어요.",
        "1306 버스의 위험은 G1300 버스의 75%보다 높아요.",
        "두 버스 모두 위험이 높지만 1306을 추천해요.",
        "G1300 버스는 잔여석이 있을 것으로 예상돼요.",
        "G1300은 남은 좌석이 75%예요.",
        "G1300은 1306의 대안이에요.",
        "1306은 곧 마감이에요.",
        # '분 전·분 뒤'가 예보 선행시간이나 남은 시간이 아니다
        "1306 버스는 마감 15분 전에 잠실에 도착해요.",
        "G1300 버스는 마감 10분 전에 도착해요.",
        "G1300 버스는 5분 전에 도착했어요.",
        "1306 버스는 마감 10분 뒤에 도착해요.",
        # 0석이었던 횟수(k)를 전체 사례 수(n)로 썼다
        "G1300 버스는 24회가 0석이었어요.",
        "1306 버스는 비슷한 사례 25건에서 0석이었어요.",
        "G1300 버스는 만석이 24회였어요.",
        # 0석 확률·횟수를 자리가 있는 쪽으로 뒤집었다
        "1306 버스는 20% 확률로 좌석이 있어요.",
        "1306 버스는 20% 확률로 여유 있어요.",
        "1306 버스는 25회 중 5회에서 자리가 남았어요.",
        # 지금 좌석인지 도착 때 좌석인지 알 수 없다
        "1306 버스는 자리가 있어요.",
        "1306은 G1300보다 자리가 많아요.",
        "1306 버스는 위험이 낮아요\ud800",
        "1306은 10분 뒤 잠실에 도착해요.",
        "1306 버스는 운행이 마감됐어요.",
    ],
)
def test_wrong_claims_fail_values_match(wrong_text: str) -> None:
    result = validate_explanation(_payload(wrong_text), _example_snapshot())

    assert result.passed is False
    assert result.checks["values_match"] is False


@pytest.mark.parametrize(
    "correct_text",
    [
        "G1300 버스는 24회 중 18회가 0석이어서 75%예요.",
        "G1300 버스의 0석 확률은 75퍼센트로 높은 편이에요. 1306 버스는 20%로 낮아요.",
        "G1300 버스는 위험이 높지만 1306 버스는 위험이 낮아요.",
        "G1300보다 1306이 20%로 위험이 더 낮아요.",
        "1306 버스는 G1300보다 위험이 낮아 추천해요.",
        "G1300 대신 1306 버스를 추천해요.",
        "추천 버스는 1306이에요.",
        "G1300 버스는 7분 뒤인 07:38에 도착하고 지금 3석 남아 있어요.",
        "G1300 버스는 7시 38분에 덕현초교.덕고개 정류장에 도착해요.",
        "1306 버스는 08:27에 잠실에 도착해 08:30 마감 안이에요.",
        "1306 버스는 8시 반까지 잠실에 도착해요.",
        "G1300 버스는 도착 10분 전 예보에서 75%였어요.",
        "G1300 버스는 도착 15분 전 예보에서 26회 중 16회가 0석이었어요.",
        "G1300 버스는 앞차 간격이 11분이에요.",
        "G1300 버스가 1306보다 먼저 도착해요.",
        "G1300과 1306은 08:30 마감 안에 도착해요.",
        "07:31:20 기준 곧 도착하는 G1300(잔여 3석)은 과거 비슷한 운행 24회 중 18회(75%)가 도착 때 "
        "0석이었어요. 08:30 마감 안에 도착하는 1306(25회 중 5회, 20%)이 상대적으로 여유로운 "
        "대안입니다.",
        "G1300 버스는 지금 좌석이 3석 남아 있어요.",
        "G1300 버스는 빈자리가 3석 남았어요.",
        "G1300 버스는 잔여 좌석 3개예요.",
        "G1300 버스는 도착까지 7분 남았어요.",
        "G1300 버스는 7분 후 도착 예정이고 현재 잔여석은 3석이에요.",
        "1306 버스는 G1300보다 늦게 오지만 위험이 낮아 추천해요.",
        "G1300 버스는 75%로 위험이 높고, 추천 버스는 1306이에요.",
        "G1300은 75%이고, 위험이 낮은 1306은 20%예요.",
        "G1300은 위험이 높으니 더 안전한 1306을 추천해요.",
        "두 버스 모두 08:30 마감 안에 도착해요.",
        "G1300 버스는 07:38에 도착할 예정이며, 과거 유사 운행 24회 중 18회에서 0석으로 도착해 "
        "무좌석 위험이 높습니다.",
        "1306 버스는 10분 뒤 도착하며 0석 위험이 20%로 낮아 마감 08:30 안에 도착할 수 있는 추천 "
        "버스입니다.",
        "1306 버스는 비슷한 운행 25회 중 5회만 0석이었고, 잠실에는 08:27에 도착할 것으로 예상돼요.",
        "G1300은 도착 시 0석일 확률이 75%로 높아요. 1306은 확률이 20%로 낮고 08:30 마감 전에 "
        "도착해 더 나은 선택이에요.",
        "07:31 기준으로 G1300 버스는 만차 위험이 75%로 높게 나타났습니다.",
        "G1300 버스는 유사 사례 24건 중 18건이 만석이었습니다.",
        "1306 버스를 이용하시는 것을 추천드려요.",
        "G1300은 약 7분 후 도착하며, 비슷한 조건의 과거 운행 24회 중 18회가 0석이었습니다.",
        "1306 버스는 현재 14석이 남아 있고, 08:27쯤 잠실에 도착할 예정입니다.",
        "1306은 08:27에 잠실에 도착해 마감 시간인 08:30을 지킬 수 있어요.",
        "두 버스 모두 마감 안에 도착하지만 1306의 무좌석 위험이 더 낮아요.",
        "1306이 G1300보다 0석 위험이 훨씬 낮습니다.",
        "따라서 08:30 마감에 맞출 수 있는 1306을 추천합니다.",
        "G1300은 잔여석이 3석뿐이에요.",
        "G1300 버스는 비슷한 운행 24건에서 18건이 0석이었어요.",
        "G1300 버스는 비슷한 운행 24회를 근거로 0석 위험이 75%예요.",
        "G1300 버스는 75% 확률로 0석일 수 있어요.",
        "1306 버스는 좌석이 없을 위험이 20%로 낮아요.",
        "G1300 버스가 1306보다 잠실에 먼저 도착해요.",
        "1306 버스는 위험이 20%로 낮고, 08:27에 목적지에 도착해요.",
    ],
)
def test_correct_explanations_pass(correct_text: str) -> None:
    result = validate_explanation(_payload(correct_text), _example_snapshot())

    assert result.passed is True, result.checks


def _scenario_snapshot(scenario: str) -> SnapshotResponse:
    snap = FakeRepository().get_scenario_snapshot("235000392", "jamsil", "08:30", scenario)
    assert snap is not None
    return snap


def _validate_for(snap: SnapshotResponse, text: str) -> bool:
    raw = json.dumps({"computedAt": snap.computed_at.isoformat(), "text": text}, ensure_ascii=False)
    return validate_explanation(raw, snap).passed


@pytest.mark.parametrize(
    ("scenario", "is_true"),
    [
        ("alt_no_alternative", True),
        ("alt_recommended", False),
        ("alt_undecidable", False),  # 정보가 부족해 판단하지 못한 것은 '없음'이 아니다
    ],
)
def test_no_bus_meets_deadline_must_match_alternative_status(scenario: str, is_true: bool) -> None:
    snap = _scenario_snapshot(scenario)
    text = f"{snap.deadline} 마감 안에 도착하는 버스가 없어요."
    assert _validate_for(snap, text) is is_true


def test_no_alternative_sentence_does_not_hide_other_wrong_claims() -> None:
    snap = _scenario_snapshot("alt_no_alternative")
    text = "G1300 버스는 5%라 위험이 낮지만 마감 안에 도착하는 버스가 없어요."
    assert _validate_for(snap, text) is False


def test_two_buses_of_same_route_are_not_mixed() -> None:
    snap = _example_snapshot()
    first = next(bus for bus in snap.buses if bus.route_name == "G1300")
    second = first.model_copy(
        update={"vehicle_id": "235000999", "current_seats": 21, "minutes_to_arrival": 19}
    )
    snap = snap.model_copy(update={"buses": [*snap.buses, second]})

    assert _validate_for(snap, "G1300 버스는 7분 뒤에 도착해요. 지금 3석 남아 있어요.") is True
    assert _validate_for(snap, "G1300 버스는 19분 뒤에 도착해요. 지금 21석 남아 있어요.") is True
    assert _validate_for(snap, "G1300 버스는 7분 뒤에 도착해요. 지금 21석 남아 있어요.") is False


def test_stale_seats_are_not_described_as_current() -> None:
    snap = _example_snapshot().model_copy(update={"stale": True})
    assert _validate_for(snap, "G1300 버스는 지금 3석 남아 있어요.") is False


@pytest.mark.parametrize("scenario", ["status_not_validated", "status_missing_input"])
def test_too_few_cases_is_not_given_as_reason_for_other_statuses(scenario: str) -> None:
    snap = _scenario_snapshot(scenario)
    text = "G1300 버스는 사례가 부족해 확률을 제공하지 않아요."
    assert _validate_for(snap, text) is False


def test_deeply_nested_json_fails_without_exception() -> None:
    result = validate_explanation("[" * 200_000, _example_snapshot())
    assert result.checks["json_format"] is False


def test_huge_number_fails_without_exception() -> None:
    result = validate_explanation(
        _payload(f"G1300 버스는 {'9' * 5000}회예요."), _example_snapshot()
    )
    assert result.checks["values_match"] is False


def test_empty_bus_list_rejects_bus_claims() -> None:
    snap = _example_snapshot().model_copy(update={"buses": []})
    snap.alternatives.candidates.clear()
    assert _validate_for(snap, "G1300 버스는 75%예요.") is False


def test_missing_probability_can_be_explained_but_not_replaced() -> None:
    snap = _scenario_snapshot("status_insufficient_cases")
    route = next(b.route_name for b in snap.buses if b.selected_lead_time_min is not None)
    target = next(b for b in snap.buses if b.route_name == route)
    selected = next(f for f in target.forecasts if f.lead_time_min == target.selected_lead_time_min)
    assert selected.no_seat_probability is None
    assert (
        _validate_for(snap, f"{route} 버스는 비슷한 사례가 부족해 확률을 제공하지 않아요.") is True
    )
    assert _validate_for(snap, f"{route} 버스는 위험이 낮아요.") is False


def test_outside_hours_message_can_quote_next_forecast_time() -> None:
    snap = _scenario_snapshot("service_outside_collection")
    start = snap.service.next_forecast_start_at
    assert start is not None
    assert _validate_for(
        snap, f"지금은 예보 시간이 아니에요. 다음 예보는 {start:%H:%M}에 시작해요."
    )
    assert not _validate_for(snap, "다음 예보는 04:11에 시작해요.")


@pytest.mark.parametrize(
    "promise", ["1306 버스는 탈 수 있어요.", "1306 버스는 앉으실 수 있습니다."]
)
def test_boarding_promise_fails_assertive_check(promise: str) -> None:
    result = validate_explanation(_payload(promise), _example_snapshot())
    assert result.checks["no_assertive_words"] is False


def test_sentences_without_space_or_ending_with_number_are_counted() -> None:
    crowded = "G1300 안내예요.1306 안내예요.추천은 1306. 확인해 주세요."
    result = validate_explanation(_payload(crowded), _example_snapshot())
    assert result.checks["max_three_sentences"] is False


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
