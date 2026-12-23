// OpenAPI(docs/openapi.json)에서 자동 생성된 `./generated` 타입을 기반으로 프론트엔드 API 타입을 내보낸다.
// 계약이 바뀌면 `npm run gen:api-types` 로 `generated.ts` 를 갱신하며, CI 에서 일치 여부를 검증한다.

import type {
  AlternativeCandidate,
  Alternatives,
  BacktestLeadComparison,
  Bus,
  DestinationItem,
  ErrorDetail,
  ErrorInfo,
  ErrorResponse,
  ExplanationResponse,
  Forecast,
  ForecastInputs,
  HealthResponse,
  MethodMetricsItem,
  ParseQueryRequest,
  ParseQueryResponse,
  PublishCriteriaSummary,
  Recommended,
  ReportSummaryResponse,
  RouteItem,
  RoutePositionsResponse,
  RouteStationItem,
  ServiceInfo,
  SnapshotResponse,
  StationItem,
  StationListResponse,
  StationRoutesResponse,
  TimeBinNoSeatItem,
  VehiclePositionItem,
} from "./generated";

// ── 공통 식별자·시각 별칭 ─────────────────────────────────────
/** ISO 8601 + "+09:00" */
export type Timestamp = string;
/** "HH:MM" (KST) */
export type TimeOfDay = string;
/** GBIS 정류소 ID, ASCII 숫자 1–20자리 */
export type StationId = string;
/** GBIS 노선 ID, ASCII 숫자 1–20자리 */
export type RouteId = string;
/** GBIS vehId, ASCII 숫자 */
export type VehicleId = string;
/** 자체 코드, ^[a-z_]{1,32}$ */
export type DestinationId = string;
/** uuid. 클라이언트는 해석하지 않는다 */
export type SnapshotId = string;

// ── 자동 생성 스키마에서 유도한 열거형·응답 타입 ───────────────
export type LeadTimeMin = Forecast["leadTimeMin"];
export type RiskLevel = NonNullable<Forecast["riskLevel"]>;
export type ForecastStatus = Forecast["status"];
export type AlternativeStatus = Alternatives["status"];
export type ServiceState = ServiceInfo["state"];
export type ApiErrorCode = ErrorInfo["code"];
export type ApiErrorDetail = ErrorDetail;
export type ApiErrorBody = ErrorResponse;

export type Station = StationItem;
export type StationsResponse = StationListResponse;
export type DestinationRoute = RouteItem;
export type Destination = DestinationItem;

export interface SnapshotQuery {
  station: StationId;
  destination: DestinationId;
  deadline?: TimeOfDay;
}

export type BusSource = Bus["source"];
export type ArrivalEstimateSource = NonNullable<Bus["arrivalEstimateSource"]>;
export type RecommendationReason = Recommended["reasonCode"];
export type RecommendedAlternative = Recommended;
export type LlmFallbackReason = NonNullable<ExplanationResponse["fallbackReason"]>;
export type VehicleState = VehiclePositionItem["state"];
export type RoutePositionsStation = RouteStationItem;
export type RoutePositionsVehicle = VehiclePositionItem;

export type {
  AlternativeCandidate,
  Alternatives,
  BacktestLeadComparison,
  Bus,
  ExplanationResponse,
  Forecast,
  ForecastInputs,
  HealthResponse,
  MethodMetricsItem,
  ParseQueryRequest,
  ParseQueryResponse,
  PublishCriteriaSummary,
  ReportSummaryResponse,
  RoutePositionsResponse,
  ServiceInfo,
  SnapshotResponse,
  StationRoutesResponse,
  TimeBinNoSeatItem,
};
