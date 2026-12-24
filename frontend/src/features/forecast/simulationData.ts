import type {
  ExplanationResponse,
  RoutePositionsResponse,
  SnapshotResponse,
} from "../../api/types";

export type SimulationScenarioId =
  | "example"
  | "status_insufficient_cases"
  | "alt_no_alternative"
  | "status_stale"
  | "published";

export interface SimulationScenarioOption {
  id: SimulationScenarioId;
  label: string;
  description: string;
}

export const SIMULATION_SCENARIOS: readonly SimulationScenarioOption[] = [
  {
    id: "example",
    label: "출근 피크 (대안 추천)",
    description: "G1300 만차 위험 높음(75%) · 1306 대안 바꿔 타기 제안",
  },
  {
    id: "status_insufficient_cases",
    label: "근거 부족",
    description: "유사 운행 20건 미만일 때 확률 비노출 · 잔여석만 표시",
  },
  {
    id: "alt_no_alternative",
    label: "마감 초과",
    description: "도착 마감(08:15) 내 도착 가능한 대안 버스가 없는 상태",
  },
  {
    id: "status_stale",
    label: "정보 오래됨",
    description: "수집 지연 시 경고 배너 표시 · 이전 예보 수치 유지",
  },
  {
    id: "published",
    label: "검증 통과",
    description: "사전 공개 기준 통과 후 '예비' 배지가 해제된 정식 예보",
  },
];

const SIMULATION_SCENARIO_SET = new Set<string>(SIMULATION_SCENARIOS.map((item) => item.id));

/**
 * URL 쿼리(`?simulate=...`)에서 시뮬레이션 시나리오 ID 를 읽는다.
 * 파라미터가 없으면 null(실데이터 모드). 값이 알 수 없거나 빈 값이면 기본 시나리오("example")로 보정한다.
 */
export function parseSimulationScenario(params: URLSearchParams): SimulationScenarioId | null {
  if (!params.has("simulate")) return null;
  const raw = params.get("simulate")?.trim() ?? "";
  if (SIMULATION_SCENARIO_SET.has(raw)) {
    return raw as SimulationScenarioId;
  }
  return "example";
}

const BASE_SNAPSHOT: SnapshotResponse = {
  snapshotId: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a11",
  computedAt: "2026-10-07T07:31:20+09:00",
  nextRefreshAt: "2026-10-07T07:31:33+09:00",
  rulesVersion: "2026-10-06.1",
  dataUpdatedAt: "2026-10-07T07:31:10+09:00",
  stale: false,
  service: { state: "in_service", message: null, nextForecastStartAt: null },
  station: { stationId: "235000392", name: "덕현초교.덕고개", directionLabel: "잠실행" },
  destination: { destinationId: "jamsil", name: "잠실" },
  deadline: "08:30",
  walkMinutesAllowed: 0,
  buses: [
    {
      routeId: "235000092",
      routeName: "G1300",
      vehicleId: "235000359",
      plateNo: "경기76바8260",
      source: "arrival_1st",
      stationArrivalAt: "2026-10-07T07:38:40+09:00",
      arrivalEstimateSource: "predict_time_sec",
      minutesToArrival: 7,
      inForecastHours: true,
      currentSeats: 3,
      seatsUpdatedAt: "2026-10-07T07:31:10+09:00",
      selectedLeadTimeMin: 10,
      forecasts: [
        {
          leadTimeMin: 15,
          status: "ok",
          issuedAt: "2026-10-07T07:23:40+09:00",
          noSeatProbability: 0.62,
          n: 26,
          k: 16,
          riskLevel: "medium",
          preliminary: true,
          inputs: { seats: 7, headwayMin: 11 },
        },
        {
          leadTimeMin: 10,
          status: "ok",
          issuedAt: "2026-10-07T07:28:40+09:00",
          noSeatProbability: 0.75,
          n: 24,
          k: 18,
          riskLevel: "high",
          preliminary: true,
          inputs: { seats: 4, headwayMin: 11 },
        },
        {
          leadTimeMin: 5,
          status: "not_yet",
          issuedAt: null,
          noSeatProbability: null,
          n: null,
          k: null,
          riskLevel: null,
          preliminary: true,
          inputs: { seats: null, headwayMin: null },
        },
      ],
    },
    {
      routeId: "235000123",
      routeName: "1306",
      vehicleId: "235010110",
      plateNo: "경기76바8309",
      source: "arrival_2nd",
      stationArrivalAt: "2026-10-07T07:42:00+09:00",
      arrivalEstimateSource: "predict_time_sec",
      minutesToArrival: 10,
      inForecastHours: true,
      currentSeats: 14,
      seatsUpdatedAt: "2026-10-07T07:31:10+09:00",
      selectedLeadTimeMin: 15,
      forecasts: [
        {
          leadTimeMin: 15,
          status: "ok",
          issuedAt: "2026-10-07T07:27:00+09:00",
          noSeatProbability: 0.2,
          n: 25,
          k: 5,
          riskLevel: "low",
          preliminary: true,
          inputs: { seats: 15, headwayMin: 14 },
        },
        {
          leadTimeMin: 10,
          status: "not_yet",
          issuedAt: null,
          noSeatProbability: null,
          n: null,
          k: null,
          riskLevel: null,
          preliminary: true,
          inputs: { seats: null, headwayMin: null },
        },
        {
          leadTimeMin: 5,
          status: "not_yet",
          issuedAt: null,
          noSeatProbability: null,
          n: null,
          k: null,
          riskLevel: null,
          preliminary: true,
          inputs: { seats: null, headwayMin: null },
        },
      ],
    },
  ],
  alternatives: {
    status: "recommended",
    recommended: { routeId: "235000123", vehicleId: "235010110", reasonCode: "lowest_risk" },
    switchSuggested: true,
    candidates: [
      {
        routeId: "235000092",
        routeName: "G1300",
        vehicleId: "235000359",
        source: "arrival_1st",
        stationArrivalAt: "2026-10-07T07:38:40+09:00",
        destinationArrivalAt: "2026-10-07T08:21:00+09:00",
        meetsDeadline: true,
        leadTimeMin: 10,
        noSeatProbability: 0.75,
        riskLevel: "high",
      },
      {
        routeId: "235000123",
        routeName: "1306",
        vehicleId: "235010110",
        source: "arrival_2nd",
        stationArrivalAt: "2026-10-07T07:42:00+09:00",
        destinationArrivalAt: "2026-10-07T08:27:00+09:00",
        meetsDeadline: true,
        leadTimeMin: 15,
        noSeatProbability: 0.2,
        riskLevel: "low",
      },
    ],
  },
};

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

const SNAPSHOT_IDS: Record<SimulationScenarioId, string> = {
  example: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a11",
  status_insufficient_cases: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a12",
  alt_no_alternative: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a13",
  status_stale: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a14",
  published: "0d6f3c1e-8a52-4f0b-9c2a-5d1f0e7b2a15",
};

const EXPLANATION_TEXTS: Record<SimulationScenarioId, string> = {
  example:
    "07:31:20 기준 곧 도착하는 G1300(잔여 3석)은 과거 비슷한 운행 24회 중 18회(75%)가 도착 때 0석이었어요. 08:30 마감 안에 도착하는 1306(25회 중 5회, 20%)이 상대적으로 여유로운 대안입니다.",
  status_insufficient_cases:
    "07:31:20 기준 G1300은 비슷한 과거 운행이 20건 미만이라 확률을 제시하지 않고 현재 잔여석(3석)만 안내해요. 함께 도착하는 1306의 과거 사례(25회 중 5회)를 참고해 주세요.",
  alt_no_alternative:
    "07:31:20 기준 도착 마감 08:15 안에 잠실에 도착할 수 있는 대안 버스가 없어요. 출발 시각이나 도착 마감을 조정해 다시 비교해 보세요.",
  status_stale:
    "07:31:20 기준 최신 수집이 지연되어 07:26:10 기준 정보를 유지하고 있어요. 현장 잔여석과 다를 수 있으니 정류장 전광판도 함께 확인해 주세요.",
  published:
    "07:31:20 기준 공개 검증을 통과한 정식 예보예요. G1300은 24회 중 18회(75%) 무좌석 위험이 높고, 08:30 마감 내 도착하는 1306(25회 중 5회, 20%)으로 바꿔 타는 편이 유리합니다.",
};

export function getSimulatedSnapshot(scenarioId: SimulationScenarioId): SnapshotResponse {
  const snapshot = clone(BASE_SNAPSHOT);
  snapshot.snapshotId = SNAPSHOT_IDS[scenarioId];

  if (scenarioId === "status_insufficient_cases") {
    const g1300 = snapshot.buses[0];
    for (const forecast of g1300.forecasts) {
      if (forecast.leadTimeMin === g1300.selectedLeadTimeMin) {
        forecast.status = "insufficient_cases";
        forecast.noSeatProbability = null;
        forecast.n = null;
        forecast.k = null;
        forecast.riskLevel = null;
      }
    }
    snapshot.alternatives.switchSuggested = false;
    snapshot.alternatives.candidates[0].noSeatProbability = null;
    snapshot.alternatives.candidates[0].riskLevel = null;
    snapshot.alternatives.candidates[0].leadTimeMin = null;
  } else if (scenarioId === "alt_no_alternative") {
    snapshot.deadline = "08:15";
    snapshot.alternatives.status = "no_alternative";
    snapshot.alternatives.recommended = null;
    snapshot.alternatives.switchSuggested = false;
    for (const candidate of snapshot.alternatives.candidates) {
      candidate.meetsDeadline = false;
    }
  } else if (scenarioId === "status_stale") {
    snapshot.stale = true;
    snapshot.dataUpdatedAt = "2026-10-07T07:26:10+09:00";
  } else if (scenarioId === "published") {
    for (const bus of snapshot.buses) {
      for (const forecast of bus.forecasts) {
        forecast.preliminary = false;
      }
    }
  }

  return snapshot;
}

export function getSimulatedExplanation(scenarioId: SimulationScenarioId): ExplanationResponse {
  return {
    snapshotId: SNAPSHOT_IDS[scenarioId],
    computedAt: BASE_SNAPSHOT.computedAt,
    source: "fallback",
    fallbackReason: "llm_disabled",
    text: EXPLANATION_TEXTS[scenarioId],
  };
}

const SIMULATED_POSITIONS_G1300: RoutePositionsResponse = {
  routeId: "235000092",
  routeName: "G1300",
  targetStationId: "235000392",
  computedAt: "2026-10-07T07:31:20+09:00",
  dataUpdatedAt: "2026-10-07T07:31:10+09:00",
  stale: false,
  inCollectionWindow: true,
  nextRefreshAt: "2026-10-07T07:31:33+09:00",
  stations: [
    {
      stationSeq: 1,
      stationId: "235000101",
      name: "양주덕정차고지",
      lat: 37.85287,
      lng: 127.06588,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 2,
      stationId: "235000210",
      name: "옥정중심상가",
      lat: 37.8265,
      lng: 127.0872,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 3,
      stationId: "235000315",
      name: "고읍지구입구",
      lat: 37.801,
      lng: 127.071,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 4,
      stationId: "235000392",
      name: "덕현초교.덕고개",
      lat: 37.79825,
      lng: 127.08073,
      isOutbound: true,
      isTarget: true,
    },
    {
      stationSeq: 5,
      stationId: "235000510",
      name: "민락2지구입구",
      lat: 37.7438,
      lng: 127.0942,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 6,
      stationId: "123000611",
      name: "잠실광역환승센터",
      lat: 37.5133,
      lng: 127.1001,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 7,
      stationId: "235000511",
      name: "민락2지구입구(양주행)",
      lat: 37.7441,
      lng: 127.0946,
      isOutbound: false,
      isTarget: false,
    },
    {
      stationSeq: 8,
      stationId: "235000409",
      name: "덕현초교.덕고개(양주행)",
      lat: 37.79835,
      lng: 127.0809,
      isOutbound: false,
      isTarget: false,
    },
  ],
  vehicles: [
    {
      vehicleId: "235000359",
      plateNo: "경기76바8260",
      stationSeq: 3,
      stationId: "235000315",
      state: "departed",
      remainSeats: 3,
      stopsToTarget: 1,
    },
    {
      vehicleId: "235000360",
      plateNo: "경기76바8298",
      stationSeq: 2,
      stationId: "235000210",
      state: "arrived",
      remainSeats: 18,
      stopsToTarget: 2,
    },
    {
      vehicleId: "235000355",
      plateNo: "경기76바8201",
      stationSeq: 5,
      stationId: "235000510",
      state: "passing",
      remainSeats: 0,
      stopsToTarget: null,
    },
  ],
};

const SIMULATED_POSITIONS_1306: RoutePositionsResponse = {
  routeId: "235000123",
  routeName: "1306",
  targetStationId: "235000392",
  computedAt: "2026-10-07T07:31:20+09:00",
  dataUpdatedAt: "2026-10-07T07:31:10+09:00",
  stale: false,
  inCollectionWindow: true,
  nextRefreshAt: "2026-10-07T07:31:33+09:00",
  stations: [
    {
      stationSeq: 1,
      stationId: "235000102",
      name: "덕정역",
      lat: 37.8432,
      lng: 127.0612,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 2,
      stationId: "235000220",
      name: "회천2동행정복지센터",
      lat: 37.8211,
      lng: 127.0695,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 3,
      stationId: "235000315",
      name: "고읍지구입구",
      lat: 37.801,
      lng: 127.071,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 4,
      stationId: "235000392",
      name: "덕현초교.덕고개",
      lat: 37.79825,
      lng: 127.08073,
      isOutbound: true,
      isTarget: true,
    },
    {
      stationSeq: 5,
      stationId: "235000520",
      name: "송산주공1단지",
      lat: 37.7364,
      lng: 127.0915,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 6,
      stationId: "123000002",
      name: "잠실역.잠실대교남단(중)",
      lat: 37.5159,
      lng: 127.0994,
      isOutbound: true,
      isTarget: false,
    },
    {
      stationSeq: 7,
      stationId: "235000409",
      name: "덕현초교.덕고개(양주행)",
      lat: 37.79835,
      lng: 127.0809,
      isOutbound: false,
      isTarget: false,
    },
  ],
  vehicles: [
    {
      vehicleId: "235010110",
      plateNo: "경기76바8309",
      stationSeq: 3,
      stationId: "235000315",
      state: "arrived",
      remainSeats: 14,
      stopsToTarget: 1,
    },
    {
      vehicleId: "235000401",
      plateNo: "경기76바8311",
      stationSeq: 5,
      stationId: "235000520",
      state: "passing",
      remainSeats: 6,
      stopsToTarget: null,
    },
  ],
};

export function getSimulatedRoutePositions(
  scenarioId: SimulationScenarioId,
): Readonly<Record<string, RoutePositionsResponse>> {
  const g1300 = clone(SIMULATED_POSITIONS_G1300);
  const r1306 = clone(SIMULATED_POSITIONS_1306);
  if (scenarioId === "status_stale") {
    g1300.stale = true;
    g1300.dataUpdatedAt = "2026-10-07T07:26:10+09:00";
    r1306.stale = true;
    r1306.dataUpdatedAt = "2026-10-07T07:26:10+09:00";
  }
  return {
    [g1300.routeId]: g1300,
    [r1306.routeId]: r1306,
  };
}
