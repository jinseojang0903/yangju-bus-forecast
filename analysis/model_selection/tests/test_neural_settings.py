"""M5·M6 의 사전 고정 설정. 큰 패키지가 없어도 확인한다."""

from model_selection.neural import NEURAL_CANDIDATES


def test_settings_match_the_preregistered_document():
    # docs/model-selection.md 8장에 적은 값이다. 바꾸려면 그 문서에 날짜와 이유를 먼저 적는다.
    network, tabpfn = NEURAL_CANDIDATES
    assert (network.id, tabpfn.id) == ("M5", "M6")
    assert network.settings == (
        {"hidden_units": 8, "l2": 0.01},
        {"hidden_units": 8, "l2": 0.001},
        {"hidden_units": 16, "l2": 0.001},
    )
    assert tabpfn.settings == ({},)


def test_neural_candidates_take_part_in_the_verdict():
    assert all(spec.is_trained for spec in NEURAL_CANDIDATES)
