"""M5·M6 시험. 용량이 큰 패키지가 필요해 CI 에서 돌린다.

직접 돌릴 때: uv run --group neural pytest -m neural
"""

import numpy as np
import pytest
from sklearn.preprocessing import StandardScaler

from model_selection.cli import EXIT_OK, main
from model_selection.neural import (
    _NETWORK_TRAIN_STEPS,
    NEURAL_CANDIDATES,
    NetworkEnsemble,
    build_tabpfn,
)
from model_selection.protocol import NETWORK_SEED_COUNT
from tests.helpers import as_record, make_row, make_rows, write_csv

pytestmark = pytest.mark.neural
SPECS = {spec.id: spec for spec in NEURAL_CANDIDATES}


@pytest.mark.parametrize("candidate_id", ["M5", "M6"])
def test_fewer_seats_mean_higher_risk_and_result_is_reproducible(candidate_id):
    spec = SPECS[candidate_id]
    rows = make_rows(15)
    targets = [make_row(seats=1), make_row(seats=28)]

    first = spec.build(spec.settings[0]).fit(rows).predict(targets)
    second = spec.build(spec.settings[0]).fit(rows).predict(targets)

    assert first[0] > 0.5 > first[1]
    np.testing.assert_array_equal(first, second)


def test_network_averages_differently_initialised_networks():
    features = np.random.default_rng(1).normal(size=(60, 6))
    labels = (features[:, 0] > 0).astype(int)
    model = NetworkEnsemble({"hidden_units": 8, "l2": 0.001}).fit(features, labels)

    kernels = [np.asarray(network.get_weights()[0]) for network in model.networks]
    assert len(kernels) == NETWORK_SEED_COUNT
    assert not any(np.array_equal(kernels[0], kernel) for kernel in kernels[1:])
    assert all(
        int(network.optimizer.iterations) == _NETWORK_TRAIN_STEPS for network in model.networks
    )
    scaled = StandardScaler().fit_transform(features).astype("float32")
    each = [np.asarray(network(scaled))[:, 0] for network in model.networks]
    probabilities = model.predict_proba(features)
    np.testing.assert_allclose(probabilities[:, 1], np.mean(each, axis=0), rtol=1e-5)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1)
    assert np.mean((probabilities[:, 1] > 0.5) == labels) > 0.9


def test_network_layers_start_from_independent_values(monkeypatch):
    monkeypatch.setattr("model_selection.neural._NETWORK_TRAIN_STEPS", 50)
    # 학습률이 0 이면 학습해도 초기값이 그대로 남는다.
    monkeypatch.setattr("model_selection.neural._NETWORK_LEARNING_RATE", 0.0)
    features = np.random.default_rng(1).normal(size=(20, 6))
    labels = (features[:, 0] > 0).astype(int)
    model = NetworkEnsemble({"hidden_units": 8, "l2": 0.001}).fit(features, labels)

    for network in model.networks:
        hidden, _, output, _ = (np.asarray(weights) for weights in network.get_weights())
        ratios = hidden[0] / output[:, 0]
        assert np.std(ratios) > 1e-3  # 같은 난수열이면 비율이 모두 같다


def test_tabpfn_uses_v2_weights():
    # 다른 버전의 가중치는 상업적 사용이 제한된다. 라이브러리를 올릴 때 기본값이 섞이지 않게 막는다.
    assert "tabpfn-v2-classifier" in str(build_tabpfn({}).model_path)


def test_tabpfn_accepts_more_than_a_thousand_rows_on_cpu():
    rows = make_rows(30)
    assert len(rows) > 1000
    probability = SPECS["M6"].build({}).fit(rows).predict([make_row(seats=0)])
    assert 0.5 < probability[0] <= 1


def test_neural_report_compares_every_free_candidate(tmp_path):
    lines: list[str] = []
    path = write_csv(tmp_path / "rows.csv", [as_record(row) for row in make_rows(12)])
    code = main(["--input", str(path), "--neural"], out=lines.append, bootstrap_samples=100)
    text = "\n".join(lines)

    assert code == EXIT_OK
    assert "| M5 |" in text
    assert "| M6 |" in text
    assert "비교하지 않은 후보: M7 Jev, M8" in text
    for package in ("tensorflow-cpu", "keras", "torch", "tabpfn"):
        assert f"{package} " in text  # 버전이 함께 적힌다
