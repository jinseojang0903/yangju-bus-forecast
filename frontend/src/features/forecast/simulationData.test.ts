import { describe, expect, it } from "vitest";
import {
  getSimulatedExplanation,
  getSimulatedRoutePositions,
  getSimulatedSnapshot,
  parseSimulationScenario,
  SIMULATION_SCENARIOS,
} from "./simulationData";

describe("parseSimulationScenario", () => {
  it("simulate 파라미터가 없으면 null 을 반환한다", () => {
    expect(parseSimulationScenario(new URLSearchParams("station=235000392"))).toBeNull();
  });

  it("유효한 시나리오 ID 를 그대로 반환한다", () => {
    for (const item of SIMULATION_SCENARIOS) {
      expect(parseSimulationScenario(new URLSearchParams(`simulate=${item.id}`))).toBe(item.id);
    }
  });

  it("알 수 없는 값이나 빈 simulate 파라미터는 example 로 보정한다", () => {
    expect(parseSimulationScenario(new URLSearchParams("simulate=1"))).toBe("example");
    expect(parseSimulationScenario(new URLSearchParams("simulate="))).toBe("example");
    expect(parseSimulationScenario(new URLSearchParams("simulate=unknown"))).toBe("example");
  });
});

describe("simulationData builders", () => {
  it("모든 시나리오의 스냅샷과 설명은 snapshotId 와 computedAt 이 일치한다", () => {
    for (const item of SIMULATION_SCENARIOS) {
      const snapshot = getSimulatedSnapshot(item.id);
      const explanation = getSimulatedExplanation(item.id);
      expect(explanation.snapshotId).toBe(snapshot.snapshotId);
      expect(explanation.computedAt).toBe(snapshot.computedAt);
      expect(snapshot.buses.length).toBeGreaterThan(0);
    }
  });

  it("시나리오별 상태 계약을 올바르게 반영한다", () => {
    const insufficient = getSimulatedSnapshot("status_insufficient_cases");
    const selectedG1300 = insufficient.buses[0].forecasts.find(
      (f) => f.leadTimeMin === insufficient.buses[0].selectedLeadTimeMin,
    );
    expect(selectedG1300?.status).toBe("insufficient_cases");
    expect(selectedG1300?.noSeatProbability).toBeNull();

    const noAlt = getSimulatedSnapshot("alt_no_alternative");
    expect(noAlt.alternatives.status).toBe("no_alternative");
    expect(noAlt.alternatives.recommended).toBeNull();

    const stale = getSimulatedSnapshot("status_stale");
    expect(stale.stale).toBe(true);
    expect(getSimulatedRoutePositions("status_stale")["235000092"].stale).toBe(true);

    const published = getSimulatedSnapshot("published");
    expect(published.buses.every((b) => b.forecasts.every((f) => !f.preliminary))).toBe(true);
  });

  it("G1300 과 1306 시뮬레이션 노선 위치를 모두 제공한다", () => {
    const positions = getSimulatedRoutePositions("example");
    expect(positions["235000092"].routeName).toBe("G1300");
    expect(positions["235000092"].vehicles.length).toBeGreaterThan(0);
    expect(positions["235000123"].routeName).toBe("1306");
    expect(positions["235000123"].vehicles.length).toBeGreaterThan(0);
  });
});
