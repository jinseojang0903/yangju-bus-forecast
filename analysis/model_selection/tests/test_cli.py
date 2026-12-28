import pytest

from model_selection import cli
from model_selection.cli import (
    EXIT_INPUT_ERROR,
    EXIT_MISSING_PACKAGE,
    EXIT_OK,
    EXIT_OUTPUT_ERROR,
    main,
)
from tests.helpers import as_record, make_rows, write_csv


@pytest.fixture
def run():
    lines: list[str] = []

    def _run(*args):
        code = main([str(arg) for arg in args], out=lines.append, bootstrap_samples=100)
        return code, "\n".join(lines)

    return _run


def _csv(tmp_path, day_count):
    records = [as_record(row) for row in make_rows(day_count)]
    return write_csv(tmp_path / "rows.csv", records)


def test_report_covers_all_candidates_and_is_saved(tmp_path, run):
    output = tmp_path / "out" / "result.md"
    code, text = run("--input", _csv(tmp_path, 45), "--output", output)

    assert code == EXIT_OK
    saved = output.read_text(encoding="utf-8")
    for candidate_id in ("M0", "M1", "M2", "M3", "M4"):
        assert f"| {candidate_id} |" in saved
    assert "'무료 최선'은" in saved
    assert "최종 결정으로 쓰지 않는다" in saved
    assert "nan" not in saved
    for candidate_id in ("M5", "M6", "M7", "M8"):
        assert candidate_id in saved.split("비교하지 않은 후보:")[1]
    assert not any(row.trip_key in text for row in make_rows(45))  # 운행편 식별자는 내보내지 않는다


def test_report_explains_when_evaluation_has_not_started(tmp_path, run):
    code, text = run("--input", _csv(tmp_path, 4))
    assert code == EXIT_OK
    assert "아직 평가를 시작하지 않았다" in text
    assert "아직 판정하지 않는다" in text


def test_report_withholds_verdict_before_the_end_condition(tmp_path, run):
    _, text = run("--input", _csv(tmp_path, 14))
    assert "| M4 |" in text
    assert "아직 판정하지 않는다" in text


def test_existing_output_is_kept_without_force(tmp_path, run):
    output = tmp_path / "result.md"
    output.write_text("기존 결과", encoding="utf-8")
    code, _ = run("--input", _csv(tmp_path, 4), "--output", output)

    assert code == EXIT_INPUT_ERROR
    assert output.read_text(encoding="utf-8") == "기존 결과"
    assert run("--input", _csv(tmp_path, 4), "--output", output, "--force")[0] == EXIT_OK


def test_neural_run_without_packages_explains_how_to_install(tmp_path, run, monkeypatch):
    monkeypatch.setattr(cli, "missing_modules", lambda: ["tensorflow"])
    code, text = run("--input", _csv(tmp_path, 4), "--neural")
    assert code == EXIT_MISSING_PACKAGE
    assert "tensorflow" in text
    assert "--group neural" in text


def test_input_is_never_overwritten(tmp_path, run):
    source = _csv(tmp_path, 4)
    before = source.read_bytes()
    assert run("--input", source, "--output", source, "--force")[0] == EXIT_INPUT_ERROR
    assert source.read_bytes() == before


def test_save_failure_is_reported_without_full_path(tmp_path, run):
    folder = tmp_path / "folder"
    folder.mkdir()
    code, text = run("--input", _csv(tmp_path, 4), "--output", folder, "--force")
    assert code == EXIT_OUTPUT_ERROR
    assert str(tmp_path) not in text


def test_unreadable_input_is_reported_without_full_path(tmp_path, run):
    code, text = run("--input", tmp_path / "missing.csv")
    assert code == EXIT_INPUT_ERROR
    assert "missing.csv" in text
    assert str(tmp_path) not in text
