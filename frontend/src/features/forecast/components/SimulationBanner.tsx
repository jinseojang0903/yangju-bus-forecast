import { cx } from "../../../lib/classNames";
import { SIMULATION_SCENARIOS, type SimulationScenarioId } from "../simulationData";
import styles from "./SimulationBanner.module.css";

interface SimulationBannerProps {
  activeScenario: SimulationScenarioId;
  onSelectScenario: (scenarioId: SimulationScenarioId) => void;
  onExit: () => void;
}

/**
 * 운영 외 시간 인터랙티브 시뮬레이션 체험 모드 배너.
 * 실데이터와 혼동하지 않도록 상단에 명확히 구분 표시하고, 시나리오 전환과 실데이터 복귀를 제공한다.
 */
export function SimulationBanner({
  activeScenario,
  onSelectScenario,
  onExit,
}: SimulationBannerProps) {
  const activeOption = SIMULATION_SCENARIOS.find((item) => item.id === activeScenario);

  return (
    <section className={styles.banner} aria-label="시뮬레이션 체험 모드">
      <div className={styles.topRow}>
        <span className={styles.badge}>시뮬레이션 체험 중</span>
        <button type="button" className={styles.exitButton} onClick={onExit}>
          실시간 데이터로 돌아가기
        </button>
      </div>
      <p className={styles.notice}>
        평일 출근 시간대(07:31 기준) 예시 데이터로 체험 중이며, 실제 실시간 예보가 아니에요.
      </p>
      {activeOption && <p className={styles.activeDesc}>{activeOption.description}</p>}
      <fieldset className={styles.pills} aria-label="체험 시나리오 선택">
        {SIMULATION_SCENARIOS.map((option) => {
          const isActive = option.id === activeScenario;
          return (
            <button
              key={option.id}
              type="button"
              aria-pressed={isActive}
              className={cx(styles.pill, isActive && styles.pillActive)}
              onClick={() => onSelectScenario(option.id)}
            >
              {option.label}
            </button>
          );
        })}
      </fieldset>
    </section>
  );
}
