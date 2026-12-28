import pytest

from model_selection.dataset import DatasetError, load_dataset
from tests.helpers import as_record, make_row, write_csv


def test_load_dataset_round_trips_rows(tmp_path):
    rows = [make_row(trip=2), make_row(trip=1, seats=0, label=1, has_enough_cases=False)]
    dataset = load_dataset(write_csv(tmp_path / "rows.csv", [as_record(r) for r in rows]))

    assert dataset.rows == (rows[1], rows[0])  # 시각순
    assert dataset.excluded_reasons == {}


def test_reference_time_is_read_in_kst(tmp_path):
    record = as_record(make_row(lead=10), reference_at="2027-01-03T21:21:00+00:00")
    row = load_dataset(write_csv(tmp_path / "rows.csv", [record])).rows[0]

    assert row.reference_minute == 6 * 60 + 21


def test_missing_input_rows_are_excluded_and_counted(tmp_path):
    records = [
        as_record(make_row(trip=1)),
        as_record(
            make_row(trip=2), status="missing_input", uncomputable_reason="seat_unknown", seats=""
        ),
        as_record(
            make_row(trip=3),
            status="missing_input",
            uncomputable_reason="no_preceding_vehicle",
            headway_min="null",
        ),
    ]
    dataset = load_dataset(write_csv(tmp_path / "rows.csv", records))

    assert len(dataset.rows) == 1
    assert dataset.excluded_reasons == {"seat_unknown": 1, "no_preceding_vehicle": 1}


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"label": ""}, "label 값이 없다"),
        ({"label": "2"}, "0 또는 1"),
        ({"status": "stale"}, "알 수 없는 status"),
        ({"route_name": "G1200"}, "비교 대상이 아닌 노선"),
        ({"lead_time_min": "7"}, "비교 대상이 아닌 선행시간"),
        ({"seats": "-1"}, "0 이상"),
        ({"seats": ""}, "seats 값이 없다"),
        ({"headway_min": "nan"}, "0 이상"),
        ({"k": "21"}, "사례 수가 맞지 않는다"),
        ({"n": "0", "k": "0"}, "사례 수가 맞지 않는다"),
        ({"reference_at": "2027-01-04T06:21:00"}, "시간대"),
        ({"reference_at": "2027-01-05T06:21:00+09:00"}, "날짜가 다르다"),
    ],
)
def test_bad_values_stop_with_line_number(tmp_path, overrides, message):
    path = write_csv(tmp_path / "rows.csv", [as_record(make_row(), **overrides)])
    with pytest.raises(DatasetError, match=message) as exc_info:
        load_dataset(path)
    assert "2번째 줄" in str(exc_info.value)


def test_duplicate_trip_and_lead_is_rejected(tmp_path):
    record = as_record(make_row())
    with pytest.raises(DatasetError, match="두 번"):
        load_dataset(write_csv(tmp_path / "rows.csv", [record, record]))


def test_label_must_agree_within_a_trip(tmp_path):
    records = [as_record(make_row(lead=5, label=0)), as_record(make_row(lead=10, label=1))]
    with pytest.raises(DatasetError, match="선행시간마다 다르다"):
        load_dataset(write_csv(tmp_path / "rows.csv", records))


def test_mixed_rule_versions_are_rejected(tmp_path):
    records = [
        as_record(make_row(trip=1)),
        as_record(make_row(trip=2), rules_version="2027-01-01.1"),
    ]
    with pytest.raises(DatasetError, match="rules_version"):
        load_dataset(write_csv(tmp_path / "rows.csv", records))


def test_missing_column_and_empty_table_are_rejected(tmp_path):
    no_columns = tmp_path / "columns.csv"
    no_columns.write_text("trip_key\nx\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="필요한 열이 없다"):
        load_dataset(no_columns)
    with pytest.raises(DatasetError, match="행이 없다"):
        load_dataset(write_csv(tmp_path / "empty.csv", []))
