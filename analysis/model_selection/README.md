# 만차 예보 모델 비교 도구

"도착할 때 0석일 확률을 무엇으로 계산할 것인가"를 같은 데이터로 비교한다.
후보, 지표, 판정 기준은 [docs/model-selection.md](../../docs/model-selection.md)에 있고 이 도구는 그것을 그대로 계산한다.
서비스와 배포에는 쓰지 않으며, 결과를 화면이나 API 에 내지 않는다.

## 지금 비교하는 후보

| ID | 방법 | 상태 |
|---|---|---|
| M0 | 과거 평균 만차율 | 구현 |
| M1 | 현재 잔여석(0석이면 1) | 구현 |
| M2 | 유사 사례 검색(현재 서비스) | 구현. 서비스가 계산한 n·k 를 그대로 읽는다 |
| M3 | 로지스틱 회귀 | 구현 |
| M4 | 그래디언트 부스팅 | 구현 |
| M5 | 작은 신경망(TensorFlow) | 구현. `--neural` 을 붙일 때만 |
| M6 | TabPFN v2 | 구현. `--neural` 을 붙일 때만 |
| M7, M8 | Jev, Jev 와 유사 사례 검색의 평균 | 아직 없음 |

M6 은 [PriorLabs TabPFN](https://github.com/PriorLabs/TabPFN) v2 가중치를 쓴다(Built with PriorLabs-TabPFN). 가중치는 저장소에 넣지 않는다.

## 1. 평가 표 준비

둘 중 하나를 쓴다. 표에는 차량 ID 가 든 운행편 키가 있으므로 `data/backtest/`(git 이 무시하는 폴더)에 두고 커밋하지 않는다.

- **DB 에서 받기:** Supabase SQL 편집기에서 [export.sql](export.sql)을 실행하고 CSV 로 내려받는다. 읽기만 한다. 편집기의 행 수 제한을 끄고 실행한다.
- **수집 원본에서 만들기:** 원본 파일을 PC 의 `data/collected/`로 복사해 실행한다. 메모리가 작은 수집 서버에서는 실행하지 않는다.

```bash
cd backend
uv run python -m app.evaluation backtest --from 2026-10-07 --to 2027-02-26 --out ../data/backtest/rows.csv
```

두 방법의 값이 완전히 같은지는 아직 확인하지 않았다. CI 는 SQL 이 스키마에서 실행되는지만 본다.
지난 날짜를 뒤늦게 적재했다면 그 뒤 날짜도 `app.pipeline build` 로 다시 계산한 다음 내보낸다. 그러지 않으면 M2 의 사례 수가 달라진다.

## 2. 비교 실행

```bash
cd analysis/model_selection
uv sync
uv run python -m model_selection --input ../../data/backtest/rows.csv --output ../../data/backtest/result.md
```

### M5·M6 까지 비교하기

TensorFlow 와 PyTorch 를 내려받는다(윈도우에서 약 500MB, 설치하면 더 크다). 사양이 낮은 PC 에서는 하지 않는다. 맥에서는 TensorFlow CPU 패키지가 없어 설치되지 않는다.
처음 실행할 때 TabPFN 가중치도 Hugging Face 에서 받는다. 계산은 PC 안에서 하고 평가 표를 밖으로 보내지 않는다.

```bash
uv run --group neural python -m model_selection --neural --input ../../data/backtest/rows.csv --output ../../data/backtest/result.md
```

### 결과 읽기

- 학습용 평일이 10일이 안 되면 쌓인 날만 보여 주고 끝난다.
- 평가 평일 30일과 만차 운행 100건을 모두 채우기 전에는 중간 수치만 보여 주고 판정하지 않는다.
- 결과에는 합계만 나온다. 판정이 나면 `docs/model-selection.md` 6·7장에 옮긴다.

## 규칙을 지키는 방법

| 규칙 | 구현 |
|---|---|
| 전날까지의 데이터로만 학습 | 평가일마다 그 전날까지의 행으로 다시 학습한다 |
| 결과를 보고 멈추지 않기 | 종료 조건을 처음 채운 날까지만 평가하고 뒤의 데이터는 쓰지 않는다 |
| 설정은 평가 전에 한 번만 | 처음 10일 안에서 뒤 5일을 차례로 예측해 고른다. 같은 표면 늘 같은 설정이 나온다 |
| 어려운 행을 건너뛰지 않기 | 확률을 내지 못한 행은 M0 값으로 채우고 제공률을 따로 적는다 |
| 모든 후보가 같은 행 | 특징을 계산하지 못한 행은 모두에게서 빼고 사유별로 센다 |

## 해석할 때 주의할 점

- M2 는 서비스 규칙대로 **같은 날 앞선 운행**도 사례로 쓴다. 학습 모델은 전날까지만 쓴다. M2 의 사례에는 06~09시 밖에 도착한 운행도 들어가지만 학습 모델의 데이터에는 없다. 둘 다 M2 에 유리하다.
- 지연 시간과 비용은 외부 호출이 있는 M7·M8 을 넣을 때 잰다.
- 판정이 M2 유지여도 M2 의 보정 오차가 10%p 를 넘으면 확률 공개는 미룬다.
- 노선 두 개, 정류장 한 곳의 겨울철 평일 결과다.

## 테스트

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

M5·M6 시험은 용량이 커서 기본으로 돌지 않는다. 비교 도구를 고친 PR 에서 GitHub CI(`analysis-neural.yml`)가 리눅스와 윈도우에서 돌린다.

테스트는 가짜 데이터만 쓴다. 테스트에서 나온 점수는 모델의 실제 성능이 아니다.
