import { cx } from "../../../lib/classNames";
import styles from "./DemoScenarioSwitcher.module.css";

export interface DemoScenarioOption {
  id: string;
  label: string;
}

export const DEMO_SCENARIOS: readonly DemoScenarioOption[] = [
  { id: "example", label: "기본 예보" },
  { id: "status_insufficient_cases", label: "근거 부족" },
  { id: "alt_no_alternative", label: "마감 초과" },
  { id: "status_stale", label: "정보 오래됨" },
  { id: "service_outside_collection", label: "수집 시간 외" },
  { id: "published", label: "검증 통과" },
];

interface DemoScenarioSwitcherProps {
  activeScenario: string | null;
  onSelect: (scenarioId: string) => void;
}

/**
 * 개발·포트폴리오 데모 모드 전용 시나리오 전환기.
 * 운영 빌드(VITE_DEMO_MODE 미설정)에서는 렌더링하지 않는다.
 */
export function DemoScenarioSwitcher({ activeScenario, onSelect }: DemoScenarioSwitcherProps) {
  const current = activeScenario || "example";
  return (
    <details className={styles.box}>
      <summary className={styles.summary}>
        <span>시연 시나리오 체험</span>
        <span>{DEMO_SCENARIOS.find((s) => s.id === current)?.label ?? current}</span>
      </summary>
      <p className={styles.hint}>
        아래 버튼을 눌러 다양한 예보·예외 상태 UI를 바로 확인할 수 있어요.
      </p>
      <fieldset className={styles.pills} aria-label="시연 시나리오 선택">
        {DEMO_SCENARIOS.map((option) => {
          const isActive = current === option.id;
          return (
            <button
              key={option.id}
              type="button"
              aria-pressed={isActive}
              className={cx(styles.pill, isActive && styles.pillActive)}
              onClick={() => onSelect(option.id)}
            >
              {option.label}
            </button>
          );
        })}
      </fieldset>
    </details>
  );
}
