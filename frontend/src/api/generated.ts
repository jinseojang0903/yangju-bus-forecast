// AUTO-GENERATED FILE — DO NOT EDIT DIRECTLY.
// Source: docs/openapi.json (run `npm run gen:api-types` to regenerate).
export interface AlternativeCandidate {
  destinationArrivalAt: string | null;
  leadTimeMin: 5 | 10 | 15 | null;
  meetsDeadline: boolean | null;
  noSeatProbability: number | null;
  riskLevel: "high" | "medium" | "low" | null;
  routeId: string;
  routeName: string;
  source: "arrival_1st" | "arrival_2nd" | "timetable_next";
  stationArrivalAt: string | null;
  vehicleId: string | null;
}

export interface Alternatives {
  candidates: AlternativeCandidate[];
  recommended: Recommended | null;
  status: "recommended" | "no_alternative" | "arrival_unavailable" | "undecidable";
  switchSuggested: boolean;
}

export interface BacktestLeadComparison {
  baselineBrier: number | null;
  caseMethod: MethodMetricsItem;
  leadTimeMin: 5 | 10 | 15;
  probabilityCoverage: number | null;
  routeName: string;
  simpleMethod: MethodMetricsItem;
  targets: number;
}

export interface Bus {
  arrivalEstimateSource: "predict_time_sec" | "predict_time_min" | "timetable" | null;
  currentSeats: number | null;
  forecasts: Forecast[];
  inForecastHours: boolean;
  minutesToArrival: number | null;
  plateNo: string | null;
  routeId: string;
  routeName: string;
  seatsUpdatedAt: string | null;
  selectedLeadTimeMin: 5 | 10 | 15 | null;
  source: "arrival_1st" | "arrival_2nd" | "timetable_next";
  stationArrivalAt: string | null;
  vehicleId: string | null;
}

export interface DestinationItem {
  destinationId: string;
  name: string;
  routes: RouteItem[];
}

export interface ErrorDetail {
  field: string;
  reason: string;
}

export interface ErrorInfo {
  code: "VALIDATION_FAILED" | "NOT_FOUND" | "METHOD_NOT_ALLOWED" | "RATE_LIMITED" | "INTERNAL_ERROR";
  details: ErrorDetail[];
  message: string;
}

export interface ErrorResponse {
  error: ErrorInfo;
}

export interface ExplanationResponse {
  computedAt: string;
  fallbackReason: "llm_disabled" | "timeout" | "check_failed" | "daily_limit" | "error" | null;
  snapshotId: string;
  source: "llm" | "fallback";
  text: string;
}

export interface Forecast {
  inputs: ForecastInputs;
  issuedAt: string | null;
  k: number | null;
  leadTimeMin: 5 | 10 | 15;
  n: number | null;
  noSeatProbability: number | null;
  preliminary: boolean;
  riskLevel: "high" | "medium" | "low" | null;
  status: "ok" | "not_yet" | "insufficient_cases" | "not_validated" | "stale" | "missing_input" | "outside_hours";
}

export interface ForecastInputs {
  headwayMin: number | null;
  seats: number | null;
}

export interface HealthResponse {
  lastSuccessAt: string | null;
  now: string;
  status: "ok" | "degraded" | "idle";
}

export interface MethodMetricsItem {
  brier: number | null;
  fn: number;
  fp: number;
  precision: number | null;
  recall: number | null;
  tn: number;
  tp: number;
}

export interface ParseQueryRequest {
  text: string;
}

export interface ParseQueryResponse {
  fallbackReason: "llm_disabled" | "timeout" | "check_failed" | "daily_limit" | "error" | null;
  message: string;
  query: ParsedQuery;
  status: "parsed" | "need_more" | "unavailable";
}

export interface ParsedQuery {
  deadline: string | null;
  destination: string | null;
  station: string | null;
}

export interface PublishCriteriaSummary {
  alertPrecisionMin: number;
  alertRecallMin: number;
  calibrationErrorMaxPp: number;
  fieldMatchMin: number;
}

export interface Recommended {
  reasonCode: "lowest_risk" | "earliest_among_equal_risk";
  routeId: string;
  vehicleId: string | null;
}

export interface ReportSummaryResponse {
  backtest: BacktestLeadComparison[];
  isSampleData: boolean;
  periodEnd: string;
  periodStart: string;
  publishCriteria: PublishCriteriaSummary;
  rulesVersion: string;
  stationId: string;
  stationName: string;
  timeBins: TimeBinNoSeatItem[];
}

export interface RouteItem {
  alightStationId: string;
  alightStationName: string;
  routeId: string;
  routeName: string;
}

export interface RoutePositionsResponse {
  computedAt: string;
  dataUpdatedAt: string | null;
  inCollectionWindow: boolean;
  nextRefreshAt: string;
  routeId: string;
  routeName: string;
  stale: boolean;
  stations: RouteStationItem[];
  targetStationId: string;
  vehicles: VehiclePositionItem[];
}

export interface RouteStationItem {
  isOutbound: boolean;
  isTarget: boolean;
  lat: number;
  lng: number;
  name: string;
  stationId: string;
  stationSeq: number;
}

export interface ServiceInfo {
  message: string | null;
  nextForecastStartAt: string | null;
  state: "in_service" | "outside_collection" | "outside_forecast_hours";
}

export interface SnapshotDestination {
  destinationId: string;
  name: string;
}

export interface SnapshotResponse {
  alternatives: Alternatives;
  buses: Bus[];
  computedAt: string;
  dataUpdatedAt: string | null;
  deadline: string | null;
  destination: SnapshotDestination;
  nextRefreshAt: string;
  rulesVersion: string;
  service: ServiceInfo;
  snapshotId: string;
  stale: boolean;
  station: SnapshotStation;
  walkMinutesAllowed: number;
}

export interface SnapshotStation {
  directionLabel: string;
  name: string;
  stationId: string;
}

export interface StationItem {
  directionLabel: string;
  mobileNo: string | null;
  name: string;
  stationId: string;
}

export interface StationListResponse {
  items: StationItem[];
}

export interface StationRoutesResponse {
  destinations: DestinationItem[];
  stationId: string;
}

export interface TimeBinNoSeatItem {
  confirmedTrips: number;
  isLowSample: boolean;
  routeId: string;
  routeName: string;
  timeBin: string;
  totalTrips: number;
  unconfirmedRate: number | null;
  zeroSeatRate: number | null;
  zeroSeatTrips: number;
}

export interface VehiclePositionItem {
  plateNo: string | null;
  remainSeats: number | null;
  state: "arrived" | "departed" | "passing" | "unknown";
  stationId: string;
  stationSeq: number;
  stopsToTarget: number | null;
  vehicleId: string;
}
