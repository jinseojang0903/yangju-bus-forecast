"""경로·파일명 상수와 환경변수 설정(Settings).

비밀값(GBIS·DB·LLM 키, 상세 헬스 토큰)은 `backend/.env` 또는 환경변수에서만 읽는다.
"""

from functools import lru_cache
from pathlib import Path
from typing import Final
from urllib.parse import unquote

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# 경로. 현재 작업 폴더가 아니라 이 파일 위치를 기준으로 잡는다.
# ---------------------------------------------------------------------------
BACKEND_DIR: Final = Path(__file__).resolve().parents[2]
REPO_ROOT: Final = BACKEND_DIR.parent
ENV_FILE: Final = BACKEND_DIR / ".env"
DEFAULT_COLLECT_DATA_DIR: Final = REPO_ROOT / "data" / "collected"
DEFAULT_LOG_DIR: Final = REPO_ROOT / "data" / "logs"
GBIS_FIXTURE_DIR: Final = BACKEND_DIR / "tests" / "fixtures" / "gbis"

RAW_POLL_FILENAME: Final = "raw_poll.jsonl"
STATUS_FILENAME: Final = "status.json"
LOCK_FILENAME: Final = "collector.lock"
LOG_FILENAME: Final = "collector.log"
# 기준정보(discover): <데이터폴더>/reference/<YYYY-MM-DD>/ 에 노선 API 원본 기록과 targets.json.
REFERENCE_DIRNAME: Final = "reference"
REFERENCE_RECORD_SUFFIX: Final = ".record.json"
TARGETS_FILENAME: Final = "targets.json"
LOG_MAX_BYTES: Final = 5 * 1024 * 1024
LOG_BACKUP_COUNT: Final = 10

# 수집 기록(JSONL)의 mode 값.
MODE_RUN: Final = "run"
MODE_ONCE: Final = "once"
# 시운전. 평가·사례에서 이 mode 의 기록은 뺀다.
MODE_TRIAL: Final = "trial"


# ---------------------------------------------------------------------------
# 환경변수
# ---------------------------------------------------------------------------
class Settings(BaseSettings):
    """`backend/.env` 와 환경변수에서 읽는다. 환경변수가 .env 보다 우선한다."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gbis_service_key: SecretStr = SecretStr("")
    database_url: SecretStr = SecretStr("")
    # 선택. DB 서버 CA 인증서 파일 경로(Supabase 대시보드에서 내려받음). 있으면 적재 스크립트가
    # sslmode=verify-full 로 접속해 서버를 확인한다. 비면 sslmode=require(암호화만).
    database_sslrootcert: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_api_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    # parse_query 질문 반복 집계용 HMAC 키(선택). 질문 원문은 저장·로그하지 않는다.
    query_hmac_key: SecretStr = SecretStr("")
    collect_data_dir: str = ""

    # 예보 API. /health/detail 의 X-Health-Token 과 비교한다. 비어 있으면 상세는 항상 404.
    health_detail_token: SecretStr = SecretStr("")
    # true 면 가짜 저장소를 쓰고 /snapshot 의 scenario 쿼리를 받는다(계약 12장).
    fake_data: bool = True
    # true 이고 수집 원본 파일이 없을 때 노선 지도용 샘플 정류장·차량 위치를 제공한다(데모 배포용).
    demo_route_map: bool = False
    # CORS 허용 출처(쉼표 구분). 비어 있으면 어떤 출처도 허용하지 않는다(계약 1.2절).
    cors_allow_origins: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]

    @property
    def service_key(self) -> str:
        """GBIS 서비스 키. Encoding 값(% 포함)이면 한 번 디코딩한다. 없으면 빈 문자열."""
        raw = self.gbis_service_key.get_secret_value().strip()
        return unquote(raw) if "%" in raw else raw

    @property
    def has_service_key(self) -> bool:
        return bool(self.service_key)

    @property
    def has_database_url(self) -> bool:
        return bool(self.database_url.get_secret_value().strip())

    @property
    def has_llm_api_key(self) -> bool:
        return bool(self.llm_api_key.get_secret_value().strip())

    @property
    def database_sslrootcert_path(self) -> Path | None:
        """DATABASE_SSLROOTCERT 경로. 비어 있으면 None."""
        configured = self.database_sslrootcert.strip()
        return Path(configured).expanduser() if configured else None

    @property
    def data_dir(self) -> Path:
        configured = self.collect_data_dir.strip()
        return Path(configured).expanduser() if configured else DEFAULT_COLLECT_DATA_DIR

    @property
    def log_dir(self) -> Path:
        # COLLECT_DATA_DIR 를 OneDrive 밖으로 옮겼으면 로그도 같이 옮겨 동기화 충돌을 피한다.
        configured = self.collect_data_dir.strip()
        return Path(configured).expanduser() / "logs" if configured else DEFAULT_LOG_DIR

    def secret_values(self) -> list[str]:
        """로그·파일에서 가릴 값. 서비스 키는 입력 원문과 디코딩 값을 모두 넣는다."""
        values = [
            self.gbis_service_key.get_secret_value().strip(),
            self.service_key,
            self.database_url.get_secret_value().strip(),
            self.llm_api_key.get_secret_value().strip(),
            self.query_hmac_key.get_secret_value().strip(),
            self.health_detail_token.get_secret_value().strip(),
        ]
        return [v for v in values if v]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
