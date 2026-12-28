"""비교 후보 M5(작은 신경망)와 M6(TabPFN v2).

TensorFlow 와 PyTorch 는 수백 MB 라서 `neural` 의존성 그룹에 따로 두고, 실제로 학습할 때만 불러온다.
설치하지 않아도 M0~M4 비교는 그대로 돌아간다.
"""

import importlib.metadata
import importlib.util
import os
from typing import Final, Self

import numpy as np
from sklearn.preprocessing import StandardScaler

from model_selection.candidates import CandidateSpec, Setting, TrainedClassifier
from model_selection.protocol import NETWORK_SEED_COUNT, RANDOM_SEED

_REQUIRED_MODULES: Final = ("tensorflow", "tabpfn")
_NETWORK_TRAIN_STEPS: Final = 300
_NETWORK_LEARNING_RATE: Final = 0.01
_TABPFN_ESTIMATORS: Final = 4


def missing_modules() -> list[str]:
    """설치되지 않은 필수 모듈. 비어 있으면 M5·M6 을 돌릴 수 있다."""
    return [name for name in _REQUIRED_MODULES if importlib.util.find_spec(name) is None]


def describe_versions() -> str:
    """결과를 다시 만들 때 필요한 라이브러리 버전."""
    # 패키지마다 이름에 - 와 _ 를 섞어 쓴다(예: tensorflow_cpu).
    installed = {
        dist.metadata["Name"].lower().replace("_", "-"): dist.version
        for dist in importlib.metadata.distributions()
    }
    names = ("tensorflow-cpu", "keras", "torch", "tabpfn")
    return ", ".join(f"{name} {installed[name]}" for name in names if name in installed)


class NetworkEnsemble:
    """은닉층 1개짜리 신경망을 시드만 바꿔 여러 개 학습하고 확률을 평균한다.

    데이터 전체를 한 묶음으로 학습해 섞는 순서에 따른 차이를 없앴다. 남는 무작위성은 초기값뿐이다.
    """

    def __init__(self, setting: Setting) -> None:
        self._setting = setting
        self._scaler = StandardScaler()
        self.networks: list = []

    def fit(self, features: np.ndarray, labels: np.ndarray) -> Self:
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        # 켜 두면 CPU 종류에 따라 계산 순서가 달라져 결과가 조금씩 바뀐다.
        os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
        import tensorflow as tf

        tf.get_logger().setLevel("ERROR")
        tf.config.experimental.enable_op_determinism()
        tf.keras.backend.clear_session()  # 날마다 새로 학습하므로 앞 모델의 메모리를 비운다

        inputs = self._scaler.fit_transform(features).astype("float32")
        targets = labels.astype("float32").reshape(-1, 1)
        batches = tf.data.Dataset.from_tensors((inputs, targets)).repeat(_NETWORK_TRAIN_STEPS)
        self.networks = [
            self._train(tf.keras, batches, inputs.shape[1], member)
            for member in range(NETWORK_SEED_COUNT)
        ]
        return self

    def _train(self, keras, batches, input_count: int, member: int):
        def initializer(layer: int):
            # 시드가 같으면 두 층이 같은 난수열로 시작해 초기값이 서로 묶인다. 모두 다르게 준다.
            return keras.initializers.GlorotUniform(seed=RANDOM_SEED * 10 + member * 2 + layer)

        penalty = keras.regularizers.L2(self._setting["l2"])
        network = keras.Sequential(
            [
                keras.layers.Input(shape=(input_count,)),
                keras.layers.Dense(
                    self._setting["hidden_units"],
                    activation="relu",
                    kernel_initializer=initializer(0),
                    kernel_regularizer=penalty,
                ),
                keras.layers.Dense(
                    1,
                    activation="sigmoid",
                    kernel_initializer=initializer(1),
                    kernel_regularizer=penalty,
                ),
            ]
        )
        network.compile(
            optimizer=keras.optimizers.Adam(_NETWORK_LEARNING_RATE),
            loss="binary_crossentropy",
            steps_per_execution=50,
        )
        network.fit(batches, epochs=1, shuffle=False, verbose=0)
        return network

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        inputs = self._scaler.transform(features).astype("float32")
        outputs = [np.asarray(network(inputs, training=False))[:, 0] for network in self.networks]
        full = np.mean(outputs, axis=0, dtype=float)
        return np.column_stack([1 - full, full])


def build_tabpfn(_: Setting):
    """미리 학습된 TabPFN v2. 기본값은 비상업 라이선스인 새 가중치라서 v2 를 명시한다."""
    from tabpfn import TabPFNClassifier
    from tabpfn.constants import ModelVersion

    return TabPFNClassifier.create_default_for_version(
        ModelVersion.V2,
        n_estimators=_TABPFN_ESTIMATORS,
        device="cpu",
        random_state=RANDOM_SEED,
        # CPU 에서는 1,000행이 넘으면 멈춘다. v2 가 다룰 수 있는 크기 안이라 느려지기만 한다.
        ignore_pretraining_limits=True,
    )


NEURAL_CANDIDATES: Final = (
    CandidateSpec(
        "M5",
        "작은 신경망(TensorFlow)",
        lambda setting: TrainedClassifier(NetworkEnsemble, setting),
        settings=(
            {"hidden_units": 8, "l2": 0.01},
            {"hidden_units": 8, "l2": 0.001},
            {"hidden_units": 16, "l2": 0.001},
        ),
        is_trained=True,
    ),
    CandidateSpec(
        "M6",
        "TabPFN v2",
        lambda setting: TrainedClassifier(build_tabpfn, setting),
        is_trained=True,
    ),
)
