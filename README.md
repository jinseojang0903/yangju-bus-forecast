# 탈 수 있을까? — 양주 광역버스 만차 예보 AI

[![Live Service](https://img.shields.io/badge/Live%20Service-Vercel-000000?logo=vercel&logoColor=white)](https://yangju-bus-forecast.vercel.app)
[![CI](https://github.com/jinseojang0903/yangju-bus-forecast/actions/workflows/ci.yml/badge.svg)](https://github.com/jinseojang0903/yangju-bus-forecast/actions/workflows/ci.yml)
![AWS EC2](https://img.shields.io/badge/AWS-EC2%20%2B%20EventBridge-FF9900?logo=amazonwebservices&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL%2017-3ECF8E?logo=supabase&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.142-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-6-3178C6?logo=typescript&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> **2026 양주시 미래인재 AI 공모전 최우수상 수상작** (SUB 02. 똑똑하고 편리한 양주)  
> 출근길 광역버스가 **내 정류장에 도착할 때 빈자리가 없을(0석) 위험**을, 과거 유사 운행의 실제 결과 비율(`n회 중 k회`)로 예보하고 도착 마감에 맞는 대안 버스를 비교해 주는 모바일 웹 서비스입니다.

| 수상 실적 | 실데이터 적재 | 클라우드 비용 절감 | 자동화 테스트 | 운영 방식 |
|---|---|---|---|---|
| **양주시 AI 공모전 최우수상** | **11만+ 건** (평일 자동 누적) | **EC2 가동 시간 ~83% 절감** | **870+건** (BE 690+ · FE 178) | **평일 무인 3단 클라우드 운영** |

---

## 라이브 서비스 & 실시간 운영 현황

**AWS EC2 수집기(Docker Compose + EventBridge 자동 스케줄러) → Supabase PostgreSQL 17 → Vercel 풀스택(React 19 + FastAPI Serverless)** 3단 클라우드 구성으로 실시간 운영 중입니다.

| 바로가기 | URL | 설명 |
|---|---|---|
| **실시간 만차 예보 서비스** | https://yangju-bus-forecast.vercel.app | 평일 출근 시간대(`06:30~09:30` KST) 실시간 만차 위험 예보·대안 추천·노선 지도 (운영 외 시간에는 실시간 안내 + 원클릭 출근 시간대 시뮬레이션 체험 제공) |
| **실데이터 무좌석 · 백테스트 리포트** | https://yangju-bus-forecast.vercel.app/report | 실제 수집·적재된 DB 기반(`isSampleData: false`) 30분대 무좌석 히트맵, 방법 A vs B 백테스트 성능 비교, 게시 기준 |
| **API 문서 (Swagger UI)** | https://yangju-bus-forecast.vercel.app/docs | FastAPI OpenAPI v2 스펙 및 라이브 API 테스트 |

### 자동 수집 · 파이프라인 운영 타임라인 (평일 KST 기준)

| 시각 (KST) | 자동 실행 주체 | 동작 내용 |
|---|---|---|
| **05:20** | **AWS EventBridge Scheduler** | EC2 수집기 인스턴스 자동 기동 → Docker 데몬 및 3개 컨테이너 자동 복구 (`restart: unless-stopped`) |
| **05:30 ~ 10:15** | **`collector` + `db-sync`** | 13개 독립 워커가 GBIS 위치·도착 API 수집 → 15초마다 Supabase PostgreSQL 17에 증분 적재 |
| **10:30** | **`pipeline-scheduler`** | 당일 수집 원본으로 파생·평가 테이블(`trip`, `trip_label`, `segment_time`, `case_feature`, `eval_forecast`) 자동 계산·업서트 |
| **11:00** | **AWS EventBridge Scheduler** | EC2 수집기 인스턴스 자동 중지 (최소 권한 IAM 역할, 24시간 가동 대비 EC2/IPv4 가동 시간 약 83% 절감) |

> **실운영 비용 제약 및 상시 체험 설계**: AWS Free Plan 크레딧 기간 제약 내에서 실제 수집기 서버(EC2 + Docker Compose)를 배포·무인 가동하고 있으며, EventBridge 평일 스케줄링으로 컴퓨팅·IPv4 가동 시간을 약 83% 절감했습니다. 평일 출근 시간 외 접속(또는 향후 크레딧 만료 이후)에도 프로덕션 화면의 **`출근 시간대 시뮬레이션 체험하기`** 버튼(`?simulate=example`)과 `/report` 누적 실데이터 리포트를 통해 핵심 기능을 상시 확인할 수 있습니다.

---

## 왜 만들었나

경기 광역버스는 **입석 금지**여서, "지금 잔여석이 3석"이라는 실시간 정보만으로는 10분 뒤 내 정류장에 도착했을 때 실제로 탈 수 있을지 판단하기 어렵습니다.

이 프로젝트는 불투명한 블랙박스 예측 모델 대신 **설명 가능하고 재현 가능한 예보 시스템**을 목표로 설계했습니다.

- **근거가 보이는 확률**: 과거 같은 노선·정류장·선행시간(5·10·15분 전)에서 잔여석(±2석)과 앞차 간격(±3분)이 비슷했던 운행 최대 30건을 찾아, 실제로 0석으로 도착한 비율을 보정 없이 **`n회 중 k회`** 그대로 보여 줍니다.
- **불확실성의 정직한 표현**: 근거 사례가 20건 미만이면 확률을 억지로 만들지 않고 현재 잔여석만 표시하며, 검증 통과 전 확률에는 반드시 **예비** 배지를 붙입니다.
- **도착 마감 기준 대안 비교**: 목적지 도착 예상 시각(구간 소요시간 90백분위)과 허용 보행시간을 합산해 마감 안에 도착할 수 있는 대안 버스(예: G1300 ↔ 1306)를 추천합니다.

---

## 주요 화면

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/01-query.png" alt="조건 입력 및 예보 원리 화면" width="100%" /><br />
      <sub><b>조건 입력 (2컬럼 반응형)</b><br />정류장·목적지·도착 마감 · 자연어 질의 · 시뮬레이션 진입</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/02-forecast.png" alt="만차 예보·노선 지도·대안 비교 대시보드" width="100%" /><br />
      <sub><b>만차 위험 예보 · 노선 지도 · 대안 비교</b><br />시뮬레이션 체험 모드의 예시 데이터 화면(실측 예보 아님)</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/03-report.png" alt="실데이터 무좌석 현황 및 백테스트 리포트" width="100%" /><br />
      <sub><b>실데이터 DB 리포트 (/report)</b><br />KPI 요약 카드 · 30분대 무좌석 현황 · 방법 A vs B 백테스트</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/04-outside-collection.png" alt="운영 외 시간 실시간 안내 및 원클릭 체험 진입" width="100%" /><br />
      <sub><b>운영 외 시간 실시간 화면</b><br />Supabase 마지막 수집 노선 지도 · 원클릭 시뮬레이션 체험</sub>
    </td>
  </tr>
</table>

---

## 시스템 아키텍처

```mermaid
flowchart LR
    EB["AWS EventBridge Scheduler<br/>평일 05:20 시작 · 11:00 중지<br/>(단일 인스턴스 최소 권한 IAM)"]
    GBIS["GBIS 공공데이터 API<br/>위치 v2 · 도착 v2 · 노선 v2"]

    subgraph EC2["AWS EC2 수집기 서버 (Docker Compose)"]
        Collector["collector (13개 독립 워커)<br/>G1300 10s · 1306 30s · 타 노선 40s"]
        JSONL["원본 JSONL · status.json<br/>(장애 격리 · 재계산 기준)"]
        DbSync["db-sync (app.loader watch)<br/>15초 증분 COPY 동기화"]
        Pipe["pipeline-scheduler (10:30 KST)<br/>trip · label · segment · feature · eval"]
    end

    DB[("Supabase PostgreSQL 17<br/>Session Pooler · 18 Tables · 전체 RLS")]

    subgraph Vercel["Vercel 프로덕션 풀스택"]
        API["FastAPI Serverless (/api/v1)<br/>Single-flight TTL Cache · RateLimiter"]
        FE["React 19 + TypeScript + Leaflet<br/>실시간 예보 · 노선 지도 · /report"]
    end

    EB -. "Start / Stop" .-> EC2
    GBIS --> Collector --> JSONL
    JSONL --> DbSync --> DB
    JSONL --> Pipe --> DB
    DB <--> API
    API <--> FE
```

> **핵심 원칙**: 이용자 요청 경로(Vercel)에서는 GBIS 외부 API를 직접 호출하지 않으며 `GBIS_SERVICE_KEY`도 저장하지 않습니다. EC2 수집기만 GBIS에 접근해 Supabase PostgreSQL 17에 적재하고, Vercel API는 DB 조회와 10초 single-flight 캐시로만 응답해 외부 API 쿼터·키 보안·응답 지연을 함께 보호합니다.

---

## 주요 엔지니어링 포인트

| 영역 | 구현 내용 |
|---|---|
| **장애 격리형 수집기** | 12개 광역 노선과 도착 정류장마다 독립 스레드 워커를 운영해, 한 노선의 지연/오류가 핵심 노선(G1300 10초 주기)을 밀리지 않게 설계. 호출 전 쿼터 선차감 및 비밀값 자동 마스킹(`Redactor`). |
| **결정론적 사례 검색·백테스트** | [`case_search.py`](backend/app/forecast/case_search.py)에서 부동소수점 오차를 없애기 위해 `Fraction`과 정수 ms 단위 비교로 동거리 tie-breaking을 고정하고, `confirmed_at < reference_at`로 미래 정보 누출을 원천 차단. |
| **캐시 스탬피드 & 보안 방어** | 키별 **single-flight** `TtlCache`, 슬라이딩 로그 IP `RateLimiter`, 청크 스트리밍까지 차단하는 본문 크기 제한 ASGI 미들웨어, `hmac.compare_digest` 상수 시간 토큰 검증, 내부 예외/입력값 비노출 에러 핸들러. |
| **데이터베이스 보안 설계** | PostgreSQL 17 18개 테이블 전체 RLS 활성화, 적재 배치 전용 최소 권한 역할(`loader_writer`, 열 단위 `UPDATE` 권한), `(jsonl_file, line_no)` 기반 멱등 적재. |
| **모바일 웹 & 지도 격리** | `react-leaflet` 대신 `leaflet`(BSD-2)을 직접 래핑해 의존성·라이선스를 통제하고 `textContent`만으로 툴팁을 렌더링해 XSS 차단. TanStack Query `keepPreviousData` 기반 무깜빡임 갱신, 360px 모바일·접근성(`role="status"`, 기호+문구 병기) 대응. |
| **자동화 테스트 & 계약 관리** | 백엔드 **690+ 테스트**(Ruff + Postgres 17 실DB 통합 시험), 프론트엔드 **178 테스트**(Biome + Vitest), FastAPI → `docs/openapi.json` → `src/api/generated.ts` 자동 타입 동기화 및 CI 드리프트 검증. |
| **Guardrailed LLM & 리포트** | 5단계 출력 검증기(`json_format`·`values_match`·`snapshot_time_match`·`no_assertive_words`·`max_three_sentences`)로 노선별 숫자·위험 방향·추천이 스냅샷과 다르거나 해석하지 못한 숫자·낱말이 있는 설명, 단정 표현을 고정 문구로 바꾸고(자연어라 틀린 문장을 모두 잡지는 못함) 3초/300회 초과 시 안전 폴백. `/report`에서 30분대 무좌석 히트맵과 방법 A/B 백테스트 비교 제공. |
| **클라우드 실운영 자동화 & 비용 최적화** | AWS EC2(`docker-compose.collector.yml` 3컨테이너) + EventBridge Scheduler(평일 `05:20` 시작 / `11:00` 중지, 단일 인스턴스 최소 권한 IAM) + Supabase PostgreSQL 17(Session Pooler) + Vercel 풀스택 3단 분리 운영으로 로컬 PC 종료 상태에서도 완전 자동 수집·갱신 및 컴퓨팅 시간 약 83% 절감. |

---

## 현재 구현 상태 및 리팩토링 로드맵

공모전 수상 이후 포트폴리오·실서비스 완성도를 높이기 위해 단계별 고도화 및 프로덕션 배포를 완료했습니다.

- [x] **Phase 0 (기반 정돈)**: 미머지 PR 통합(`app.loader`, `loader_writer` 역할, 수집 상태 배지 UI), 일반 PostgreSQL 호환 마이그레이션 가드, Docker/Compose, GitHub Actions CI, README·문서 정비
- [x] **Phase 1 (구조 리팩토링)**: `settings.py`·`collector.py` 책임 분리, 공휴일 판정 단일화, 죽은 DB 스텁 제거, `Repository`↔`Service`·`Cache`/`RateLimit` 프로토콜 분리, FastAPI `lifespan`·`X-Request-ID`, OpenAPI → TypeScript 자동 타입 생성, 지도 타일 환경변수화
- [x] **Phase 2 (실데이터 예보 & Guardrailed LLM)**: `forecast_bus`·`segment_p90`·`predicted_arrival`·`PostgresForecastRepository` 연결, LLM 5단계 출력 검증기(`json_format`·`values_match`·`snapshot_time_match`·`no_assertive_words`·`max_three_sentences`) 및 타임아웃/일일 한도 자동 폴백(F08) 구현
- [x] **Phase 3 (포트폴리오 쇼케이스)**: 인터랙티브 데모 시나리오 스위처 UI(`VITE_DEMO_MODE`), 30분대 무좌석 현황·방법 A/B 백테스트 비교 리포트 API(`GET /api/v1/reports/summary`) 및 `/report` 대시보드, Docker 원클릭 데모 실행 완성
- [x] **프로덕션 배포 (Vercel)**: React 19 SPA + FastAPI Serverless 단일 풀스택 배포(`vercel.json`, `api/index.py`), 데모 노선 위치 저장소(`DEMO_ROUTE_MAP`) 연동 및 라이브 데모 공개
- [x] **실시간 자동 수집·파이프라인 스택**: JSONL 증분 DB 동기화 워커(`app.loader watch`), 파생 테이블 자동 적재(`app.pipeline`: `trip`·`trip_label`·`segment_time`·`case_feature`·`eval_forecast`), 분리 환경용 DB 기반 노선 지도·수집 상태 저장소, `systemd` 타이머 및 `docker-compose.collector.yml` 원클릭 수집기 스택 완성
- [x] **실서비스 3단 클라우드 운영 전환 (AWS EC2 → Supabase → Vercel)**: AWS EC2 수집기 스택(Docker Compose 3컨테이너) + EventBridge 평일 자동 시작/중지 스케줄러(최소 권한 IAM) + Supabase PostgreSQL 17 실데이터 백필·15초 자동 동기화 + Vercel 프로덕션 실DB 전환(`FAKE_DATA=false`) 및 엔드투엔드 검증 완료
- [x] **UX · 대시보드 리디자인 & 운영 외 시간 체험 모드 (`#16`, `#17`, `#18`)**: 실데이터 계약을 유지한 `?simulate=` 원클릭 시뮬레이션 체험 모드, Pretendard·경기 광역버스 배지·위험도 게이지·PC 2컬럼 반응형 대시보드·`/report` KPI 카드 리디자인, 아키텍처 의사결정(ADR) 문서 및 최신 스크린샷 반영 완료

---

## 빠른 시작

### 방법 1. Docker Compose (원클릭 실행)

PostgreSQL 17(스키마 자동 초기화) + FastAPI 백엔드(데모 시나리오 모드) + React/Nginx 프론트엔드를 한 번에 실행합니다.

```bash
docker compose up --build
```

- 웹 화면(예보 & 시연 시나리오 스위처): http://localhost:3000
- 무좌석 현황 · 백테스트 리포트: http://localhost:3000/report
- API 문서 (Swagger UI): http://localhost:8000/docs

### 방법 2. 로컬 개발 환경

**요구사항**: [uv](https://docs.astral.sh/uv/) (Python 3.12+), Node.js 22+ (권장 24)

```bash
# 1) 백엔드 실행 (포트 8000)
cd backend
cp .env.example .env
uv sync
uv run uvicorn app.main:app --reload

# 2) 프론트엔드 실행 (포트 5173, /api → 8000 프록시)
cd ../frontend
npm ci
npm run dev
```

### 테스트 · 린트 · 빌드

```bash
# 백엔드
cd backend
uv run pytest -q
uv run ruff check .
uv run ruff format --check .

# 프론트엔드
cd frontend
npm run lint
npm run test
npm run build
```

### 주요 배치 CLI 명령 (`backend/` 기준)

| 명령 | 설명 |
|---|---|
| `uv run python -m app.collector status` | 오늘 수집 상태 JSON 요약 |
| `uv run python -m app.collector run` | 평일 05:30~10:15 KST 독립 워커 자동 수집 |
| `uv run python -m app.collector run --trial-until HH:MM` | 시운전 수집 (`mode: trial`, 평가 제외) |
| `uv run python -m app.loader load --date YYYY-MM-DD --dry-run` | JSONL → PostgreSQL 적재 건수 사전 확인 |
| `uv run python -m app.loader watch --interval-sec 15` | 수집 중 JSONL 신규 줄을 15초마다 DB 에 증분 동기화 |
| `uv run python -m app.pipeline daily` | 일별 JSONL 최종 적재 + 파생 테이블(`trip`~`eval_forecast`) 계산·업서트. 최근 30일의 빠진 날 보충, 실패 시 재시도 |
| `uv run python -m app.pipeline daemon --run-at 10:30` | 평일 10:30 KST 자동 일일 파생 파이프라인 스케줄러 |
| `uv run python -m app.labeling report --date YYYY-MM-DD` | 일별 운행편 재구성 및 정답 라벨 등급 리포트 |
| `uv run python -m app.evaluation backtest --from YYYY-MM-DD --to YYYY-MM-DD` | 단순 기준(방법 A) vs 사례 검색(방법 B) 백테스트 |

---

## 저장소 구조

```text
.
├── .github/workflows/ci.yml   # GitHub Actions (BE/FE 테스트·린트·Postgres 17 통합·OpenAPI 검증)
├── vercel.json                # Vercel 단일 풀스택 배포 설정 (React SPA + FastAPI)
├── api/index.py               # Vercel Python Serverless Function 진입점
├── docker-compose.yml         # 로컬 원클릭 실행 (Postgres 17 + FastAPI + Nginx/React)
├── docker-compose.collector.yml # 상시 수집기 서버 스택 (collector + 15초 DB sync + 일일 파이프라인)
├── backend/
│   ├── app/
│   │   ├── api/               # FastAPI v1 라우터 및 DI
│   │   ├── collector/         # GBIS 독립 워커 수집기, 쿼터·잠금·마스킹
│   │   ├── core/              # 설정, 에러 처리, 레이트 리밋, 보안, 본문 제한 미들웨어
│   │   ├── evaluation/        # 백테스트 엔진 및 정밀도·재현율·Brier 집계
│   │   ├── forecast/          # 사례 특징·검색, 선행시간·위험 등급, 대안 결정 순수 함수
│   │   ├── labeling/          # 운행편 재구성 및 '도착 상태 0석' 정답 라벨
│   │   ├── llm/               # Guardrailed LLM 설명·질의 파서 및 5단계 출력 검증기
│   │   ├── loader/            # JSONL → PostgreSQL 멱등 적재 배치 및 증분 동기화 워커(watch)
│   │   ├── pipeline/          # 파생 테이블(trip·label·segment·case_feature·eval) 자동 적재 배치
│   │   ├── repositories/      # 데이터 접근 계층 (Postgres 예보·지도·수집상태·리포트, Fake 시나리오)
│   │   ├── schemas/           # Pydantic 계약 v2 응답/요청 모델
│   │   └── services/          # 비즈니스 서비스 및 single-flight TTL 캐시
│   ├── migrations/            # PostgreSQL 17 스키마(0001), 최소 권한 역할(0002), 되돌리기 SQL
│   └── tests/                 # 단위·API·수집기·적재·라벨·평가·Postgres 통합 테스트
├── frontend/
│   └── src/
│       ├── api/               # Fetch 클라이언트, TanStack Query 설정, OpenAPI 생성 타입
│       ├── components/        # 공통 UI 및 격리된 Leaflet 노선 지도
│       └── features/          # query · forecast · alternatives · routeMap · health · report · status
├── deploy/                    # 서버 systemd 서비스 및 운영/백업 가이드
└── docs/                      # API 계약, DB 스키마, 계산 인터페이스, OpenAPI, 스크린샷
```

---

## 설계 문서

- [**아키텍처 의사결정 기록 (ADR) 및 운영 트러블슈팅**](docs/architecture-decisions.md)
- [**만차 예보 모델 비교와 선택 기록**](docs/model-selection.md) (설계 단계, 결과 없음)
- [API 계약서 (v2)](docs/api-contract.md) · [OpenAPI 스펙](docs/openapi.json)
- [데이터베이스 스키마 설계](docs/db-schema.md)
- [계산 함수 입출력 인터페이스](docs/compute-interface.md)
- [기획안 대조 점검표](docs/proposal-gaps.md)
- [서버 운영·배포 가이드](deploy/README.md)
- [도메인 고정 규칙 및 작업 원칙](CLAUDE.md)

## 라이선스

[MIT License](LICENSE)
