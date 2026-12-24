"""의존성 주입(설정·시계·저장소·서비스·호출 제한). 가짜 → DB 저장소 교체 지점은 get_repository."""

import ipaddress
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request

from app.core.errors import RateLimitedError
from app.core.ratelimit import RateLimitBackend
from app.core.settings import API_RATE_LIMITS, KST, RateLimitRule, Settings
from app.llm.client import DailyQuotaTracker, LlmClient, LlmLogStore
from app.llm.explainer import SnapshotExplainer
from app.llm.query_parser import LlmQueryParser
from app.repositories.base import ForecastRepository
from app.repositories.collector_status import CollectorStatusRepository
from app.repositories.demo_route_positions import (
    DemoRoutePositionRepository,
    FallbackRoutePositionRepository,
)
from app.repositories.reports import (
    FakeReportRepository,
    PostgresReportRepository,
    ReportRepository,
)
from app.repositories.route_positions import RoutePositionRepository, RoutePositionStore
from app.schemas.route_positions import RoutePositionsResponse
from app.schemas.snapshot import SnapshotResponse
from app.services.cache import CacheBackend
from app.services.health import HealthService
from app.services.parse_query import ParseQueryService
from app.services.reports import ReportService
from app.services.route_positions import RoutePositionService
from app.services.snapshot import SnapshotService
from app.services.stations import StationService


def get_app_settings(request: Request) -> Settings:
    """create_app 에 넘긴 설정. 테스트는 Settings 를 직접 만들어 넘긴다."""
    return request.app.state.settings


def get_now() -> datetime:
    """지금 시각(KST). 테스트에서 dependency_overrides 로 고정한다."""
    return datetime.now(KST)


def get_repository(request: Request) -> ForecastRepository:
    """예보 저장소. 지금은 FAKE_DATA=true 일 때의 가짜 저장소뿐이다.

    TODO(backend-dev/2026-10-06): DB 저장소(psycopg)를 만들면 FAKE_DATA=false 일 때 그것을
    돌려준다. 그 전까지 FAKE_DATA=false 면 500(INTERNAL_ERROR)으로 답한다.
    """
    repository = request.app.state.repository
    if repository is None:
        raise RuntimeError("FAKE_DATA=false 인데 DB 저장소가 아직 없다")
    return repository


def get_collector_status_repository(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> CollectorStatusRepository:
    return CollectorStatusRepository(settings.data_dir)


def get_health_service(
    repository: Annotated[CollectorStatusRepository, Depends(get_collector_status_repository)],
) -> HealthService:
    return HealthService(repository)


def get_station_service(
    repository: Annotated[ForecastRepository, Depends(get_repository)],
) -> StationService:
    return StationService(repository)


def get_llm_client(request: Request) -> LlmClient | None:
    """LLM 클라이언트. LLM_API_KEY 가 없으면 None(고정 문구 폴백). 테스트에서 오버라이드 가능."""
    return request.app.state.llm_client


def _llm_log_store(repository: object) -> LlmLogStore | None:
    return repository if hasattr(repository, "save_llm_log") else None  # type: ignore[return-value]


def get_snapshot_service(
    request: Request,
    repository: Annotated[ForecastRepository, Depends(get_repository)],
    now: Annotated[datetime, Depends(get_now)],
    llm_client: Annotated[LlmClient | None, Depends(get_llm_client)],
) -> SnapshotService:
    cache: CacheBackend[SnapshotResponse | None] = request.app.state.snapshot_cache
    quota: DailyQuotaTracker = request.app.state.llm_quota
    explainer = SnapshotExplainer(
        llm_client,
        quota=quota,
        log_store=_llm_log_store(repository),
    )
    return SnapshotService(repository, cache, now, explainer=explainer)


def get_route_position_repository(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> RoutePositionStore:
    """노선 지도용 저장소. 실제 수집 파일을 우선 읽고, DEMO_ROUTE_MAP=true 면 샘플로 폴백."""
    primary = RoutePositionRepository(settings.data_dir)
    if settings.demo_route_map:
        return FallbackRoutePositionRepository(primary, DemoRoutePositionRepository())
    return primary


def get_route_position_service(
    request: Request,
    repository: Annotated[RoutePositionStore, Depends(get_route_position_repository)],
    now: Annotated[datetime, Depends(get_now)],
) -> RoutePositionService:
    cache: CacheBackend[RoutePositionsResponse | None] = request.app.state.route_positions_cache
    return RoutePositionService(repository, cache, now)


def get_report_repository(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReportRepository:
    if settings.fake_data:
        return FakeReportRepository()
    if settings.has_database_url:
        return PostgresReportRepository(
            settings.database_url.get_secret_value().strip(),
            sslrootcert=settings.database_sslrootcert_path,
        )
    raise RuntimeError("FAKE_DATA=false 인데 리포트 DB 설정이 없다")


def get_report_service(
    repository: Annotated[ReportRepository, Depends(get_report_repository)],
) -> ReportService:
    return ReportService(repository)


def get_parse_query_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    now: Annotated[datetime, Depends(get_now)],
    llm_client: Annotated[LlmClient | None, Depends(get_llm_client)],
) -> ParseQueryService:
    if llm_client is None:
        return ParseQueryService(None, now)
    repository: ForecastRepository | None = request.app.state.repository
    stations_payload: list[dict[str, str]] = []
    destinations_payload: list[dict[str, str]] = []
    seen_destinations: set[str] = set()
    if repository is not None:
        for station in repository.list_stations():
            stations_payload.append(
                {
                    "stationId": station.station_id,
                    "name": station.name,
                    "directionLabel": station.direction_label,
                }
            )
            routes = repository.get_station_routes(station.station_id)
            if routes is not None:
                for dest in routes.destinations:
                    if dest.destination_id not in seen_destinations:
                        seen_destinations.add(dest.destination_id)
                        destinations_payload.append(
                            {"destinationId": dest.destination_id, "name": dest.name}
                        )
    quota: DailyQuotaTracker = request.app.state.llm_quota
    parser = LlmQueryParser(
        llm_client,
        stations=stations_payload,
        destinations=destinations_payload,
        quota=quota,
        log_store=_llm_log_store(repository),
        query_hmac_key=settings.query_hmac_key.get_secret_value().strip(),
    )
    return ParseQueryService(parser, now)


def client_key(host: str | None) -> str:
    """호출 제한을 셀 클라이언트 키. IPv6 는 /64 로 묶는다(한 가입자가 /64 를 통째로 쓴다).

    IPv4·IPv4 매핑 IPv6 는 주소 그대로, 주소가 아니면(테스트 등) 문자열 그대로 쓴다.
    """
    if not host:
        return "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network(f"{address}/64", strict=False))
    return str(address)


def _client_key(request: Request) -> str:
    # 프록시 뒤에 두면 uvicorn --proxy-headers 와 --forwarded-allow-ips 로 실제 IP 를 받는다.
    # X-Forwarded-For 를 직접 읽지 않는다(이용자가 위조할 수 있다).
    return client_key(request.client.host if request.client else None)


def rate_limit(bucket: str, rules: Sequence[RateLimitRule]) -> Callable[[Request], Awaitable[None]]:
    """경로 묶음(bucket)별 IP 호출 제한 의존성. 초과하면 RateLimitedError(429)."""

    async def dependency(request: Request) -> None:
        limiter: RateLimitBackend = request.app.state.rate_limiter
        retry_after = limiter.hit(bucket, rules, _client_key(request))
        if retry_after is not None:
            raise RateLimitedError(retry_after)

    return dependency


limit_snapshot = rate_limit("snapshot", API_RATE_LIMITS.snapshot)
limit_explanation = rate_limit("explanation", API_RATE_LIMITS.explanation)
limit_parse_query = rate_limit("parse_query", API_RATE_LIMITS.parse_query)
limit_default_get = rate_limit("default_get", API_RATE_LIMITS.default_get)
