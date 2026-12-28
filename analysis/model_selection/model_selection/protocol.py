"""실험 전에 고정한 값(docs/model-selection.md 3~5장).

결과를 본 뒤에 바꾸지 않는다. 바꿔야 하면 그 문서 8장에 날짜와 이유를 먼저 적는다.
LEAD_TIMES_MIN·ALERT_PROBABILITY_MIN·CALIBRATION_ERROR_MAX 는 서비스 규칙
(backend/app/core/rules.py)과 같아야 한다. 서비스 코드를 설치하지 않고 돌리려고 값을 옮겨
적었고, 같은지는 테스트가 확인한다.
"""

from typing import Final

ROUTE_NAMES: Final = ("G1300", "1306")
LEAD_TIMES_MIN: Final = (5, 10, 15)

# 4장 비교 방법
MIN_TRAIN_DAYS: Final = 10  # 학습용 평일이 이만큼 쌓인 다음 날부터 평가한다
MIN_EVAL_DAYS: Final = 30
MIN_EVAL_FULL_TRIPS: Final = 100  # 평가 기간의 만차(도착 시 0석) 운행 수
# 설정 선택: 평가 전 데이터 안에서도 앞 날짜로 학습하고 다음 날로 고른다. 그때 필요한 최소 학습일.
SETTING_MIN_TRAIN_DAYS: Final = 5
RANDOM_SEED: Final = 20261228
NETWORK_SEED_COUNT: Final = 5  # M5 는 시드 5개의 평균 확률을 쓴다

# 지표
CALIBRATION_BINS: Final = 10
ALERT_PROBABILITY_MIN: Final = 0.7
BOOTSTRAP_SAMPLES: Final = 10_000
CONFIDENCE_LEVEL: Final = 0.95

# 5장 판정 기준
CALIBRATION_ERROR_MAX: Final = 0.10

# 2장 후보 중 기본 실행에 없는 것. 하나라도 비교하지 않았으면 최종 결정으로 쓰지 않는다.
# M5·M6 은 --neural 로 더하고, M7·M8 은 아직 구현하지 않았다.
OPTIONAL_CANDIDATES: Final = {
    "M5": "작은 신경망(TensorFlow)",
    "M6": "TabPFN v2",
    "M7": "Jev",
    "M8": "Jev 와 유사 사례 검색의 가중 평균",
}
