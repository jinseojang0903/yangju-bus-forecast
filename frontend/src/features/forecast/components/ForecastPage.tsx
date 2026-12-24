import { useId } from "react";
import { Link, useSearchParams } from "react-router";
import type { SnapshotRequest } from "../../../api/endpoints";
import type {
  ExplanationResponse,
  RoutePositionsResponse,
  SnapshotResponse,
} from "../../../api/types";
import { ErrorMessage } from "../../../components/ErrorMessage";
import { Notice } from "../../../components/Notice";
import { AlternativesSection } from "../../alternatives/components/AlternativesSection";
import { RouteMapSection } from "../../routeMap/components/RouteMapSection";
import { ServiceNotice } from "../../status/components/ServiceNotice";
import { SnapshotStaleNotice } from "../../status/components/SnapshotStaleNotice";
import { busKey } from "../busForecast";
import { useSnapshot } from "../hooks/useSnapshot";
import {
  getSimulatedExplanation,
  getSimulatedRoutePositions,
  getSimulatedSnapshot,
  parseSimulationScenario,
  type SimulationScenarioId,
} from "../simulationData";
import { readSnapshotRequest } from "../snapshotRequest";
import { BusForecastCard } from "./BusForecastCard";
import { DemoScenarioSwitcher } from "./DemoScenarioSwitcher";
import { ExplanationPanel } from "./ExplanationPanel";
import styles from "./ForecastPage.module.css";
import { SimulationBanner } from "./SimulationBanner";
import { SnapshotHeader } from "./SnapshotHeader";

function isDemoMode(): boolean {
  return import.meta.env.DEV || import.meta.env.VITE_DEMO_MODE === "true";
}

/** /forecast?station=&destination=&deadline= (운영 외 시간에는 &simulate= 체험 모드도 지원) */
export function ForecastPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const demoEnabled = isDemoMode();
  const simulationScenario = parseSimulationScenario(searchParams);
  const request = readSnapshotRequest(searchParams, demoEnabled);

  const handleStartSimulation = (scenarioId: SimulationScenarioId = "example") => {
    const next = new URLSearchParams(searchParams);
    if (!next.get("station")) next.set("station", "235000392");
    if (!next.get("destination")) next.set("destination", "jamsil");
    if (!next.get("deadline")) next.set("deadline", "08:30");
    next.set("simulate", scenarioId);
    setSearchParams(next, { replace: true });
  };

  const handleExitSimulation = () => {
    const next = new URLSearchParams(searchParams);
    next.delete("simulate");
    setSearchParams(next, { replace: true });
  };

  if (simulationScenario !== null) {
    return (
      <SimulatedForecastView
        scenarioId={simulationScenario}
        onSelectScenario={handleStartSimulation}
        onExit={handleExitSimulation}
      />
    );
  }

  if (!request) {
    return (
      <Notice tone="warning" title="조회 조건이 없어요">
        <p>출발 정류장과 목적지를 먼저 골라 주세요.</p>
        <Link to="/">조건 고르기</Link>
      </Notice>
    );
  }

  const handleSelectScenario = (scenarioId: string) => {
    const next = new URLSearchParams(searchParams);
    if (scenarioId === "example") {
      next.delete("scenario");
    } else {
      next.set("scenario", scenarioId);
    }
    setSearchParams(next, { replace: true });
  };

  return (
    <ForecastView
      request={request}
      demoEnabled={demoEnabled}
      onSelectScenario={handleSelectScenario}
      onStartSimulation={() => handleStartSimulation("example")}
    />
  );
}

function SimulatedForecastView({
  scenarioId,
  onSelectScenario,
  onExit,
}: {
  scenarioId: SimulationScenarioId;
  onSelectScenario: (scenarioId: SimulationScenarioId) => void;
  onExit: () => void;
}) {
  const snapshot = getSimulatedSnapshot(scenarioId);
  const explanation = getSimulatedExplanation(scenarioId);
  const positions = getSimulatedRoutePositions(scenarioId);

  return (
    <ForecastContent
      snapshot={snapshot}
      isRefreshing={false}
      topBanner={
        <SimulationBanner
          activeScenario={scenarioId}
          onSelectScenario={onSelectScenario}
          onExit={onExit}
        />
      }
      simulatedExplanation={explanation}
      simulatedPositions={positions}
    />
  );
}

function ForecastView({
  request,
  demoEnabled,
  onSelectScenario,
  onStartSimulation,
}: {
  request: SnapshotRequest;
  demoEnabled: boolean;
  onSelectScenario: (scenarioId: string) => void;
  onStartSimulation: () => void;
}) {
  const { data: snapshot, error, isPending, isFetching, refetch } = useSnapshot(request);
  const retry = () => {
    void refetch();
  };

  if (isPending) {
    return (
      <p className={styles.loading} aria-live="polite">
        예보를 불러오는 중…
      </p>
    );
  }
  if (!snapshot) {
    return (
      <>
        <BackLink />
        <ErrorMessage error={error} onRetry={retry} />
      </>
    );
  }

  return (
    <ForecastContent
      snapshot={snapshot}
      isRefreshing={isFetching}
      error={error}
      onRetry={retry}
      onStartSimulation={onStartSimulation}
      topBanner={
        demoEnabled ? (
          <DemoScenarioSwitcher
            activeScenario={request.scenario ?? null}
            onSelect={onSelectScenario}
          />
        ) : undefined
      }
    />
  );
}

function ForecastContent({
  snapshot,
  isRefreshing,
  error,
  onRetry,
  topBanner,
  onStartSimulation,
  simulatedExplanation,
  simulatedPositions,
}: {
  snapshot: SnapshotResponse;
  isRefreshing: boolean;
  error?: unknown;
  onRetry?: () => void;
  topBanner?: React.ReactNode;
  onStartSimulation?: () => void;
  simulatedExplanation?: ExplanationResponse;
  simulatedPositions?: Readonly<Record<string, RoutePositionsResponse>>;
}) {
  const showAlternatives =
    snapshot.service.state === "in_service" || snapshot.alternatives.candidates.length > 0;

  return (
    <div className={styles.page}>
      <BackLink />
      {topBanner}
      <SnapshotHeader snapshot={snapshot} isRefreshing={isRefreshing} />
      {/* 갱신이 실패해도 이전 숫자는 그대로 두고 위에 안내만 띄운다 */}
      {error && onRetry ? <ErrorMessage error={error} onRetry={onRetry} compact /> : null}
      <ServiceNotice service={snapshot.service} onStartSimulation={onStartSimulation} />
      {snapshot.stale && <SnapshotStaleNotice dataUpdatedAt={snapshot.dataUpdatedAt} />}
      <BusList snapshot={snapshot} />
      <RouteMapSection snapshot={snapshot} simulatedPositions={simulatedPositions} />
      <ExplanationPanel
        snapshotId={snapshot.snapshotId}
        computedAt={snapshot.computedAt}
        simulatedExplanation={simulatedExplanation}
      />
      {showAlternatives && <AlternativesSection snapshot={snapshot} />}
      <p className={styles.footnote}>
        숫자는 과거 비슷한 운행의 실제 결과 비율이며, 탑승을 보장하지 않아요. 규칙 버전{" "}
        {snapshot.rulesVersion}
      </p>
    </div>
  );
}

function BusList({ snapshot }: { snapshot: SnapshotResponse }) {
  const headingId = useId();
  if (snapshot.buses.length === 0) {
    // 수집 시간 밖은 ServiceNotice 가 이미 설명한다.
    if (snapshot.service.state === "outside_collection") return null;
    return <p className={styles.empty}>지금 도착 예정인 버스가 없어요.</p>;
  }
  return (
    <section className={styles.buses} aria-labelledby={headingId}>
      <h2 id={headingId} className={styles.heading}>
        도착 예정 버스
      </h2>
      <ul className={styles.busList}>
        {snapshot.buses.map((bus) => (
          <li key={busKey(bus)}>
            <BusForecastCard
              bus={bus}
              isSnapshotStale={snapshot.stale}
              dataUpdatedAt={snapshot.dataUpdatedAt}
            />
          </li>
        ))}
      </ul>
    </section>
  );
}

function BackLink() {
  return (
    <Link to="/" className={styles.back}>
      ← 조건 바꾸기
    </Link>
  );
}
