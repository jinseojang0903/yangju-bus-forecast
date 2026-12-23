"""Vercel Python Serverless(ASGI) 진입점.

Vercel 은 `/api/index.py` 의 `app` ASGI 객체를 FastAPI 서버리스 함수로 실행한다.
환경변수를 따로 주지 않으면 포트폴리오 데모 모드(`FAKE_DATA=true`, `DEMO_ROUTE_MAP=true`)로
동작하며, Vercel 프로젝트 환경변수에서 `FAKE_DATA=false` 와 `DATABASE_URL` 을 지정하면
실데이터 PostgreSQL 모드로 바로 전환할 수 있다.
"""

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.settings import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


app = create_app(
    Settings(
        _env_file=None,
        fake_data=_env_bool("FAKE_DATA", True),
        demo_route_map=_env_bool("DEMO_ROUTE_MAP", True),
    )
)
