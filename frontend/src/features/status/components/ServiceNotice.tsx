import { Link } from "react-router";
import type { ServiceInfo } from "../../../api/types";
import { Notice } from "../../../components/Notice";
import {
  NEXT_FORECAST_START_LABEL,
  NEXT_FORECAST_START_UNKNOWN,
  SERVICE_OUTSIDE_TITLE,
  SERVICE_STATE_TEXT,
} from "../../../lib/labels";
import { formatKstDateTime } from "../../../lib/time";
import styles from "./ServiceNotice.module.css";

interface ServiceNoticeProps {
  service: ServiceInfo;
  onStartSimulation?: () => void;
}

/**
 * 서비스 시간 밖(계약 2.2절) 안내. 오류가 아니라 정상 상태이므로 경고색을 쓰지 않는다.
 * in_service 이면 아무것도 그리지 않는다.
 */
export function ServiceNotice({ service, onStartSimulation }: ServiceNoticeProps) {
  if (service.state === "in_service") return null;
  return (
    <Notice tone="info" title={SERVICE_OUTSIDE_TITLE}>
      <p>{SERVICE_STATE_TEXT[service.state]}</p>
      {service.nextForecastStartAt ? (
        <p>
          {NEXT_FORECAST_START_LABEL}{" "}
          <time dateTime={service.nextForecastStartAt}>
            {formatKstDateTime(service.nextForecastStartAt)}
          </time>
        </p>
      ) : (
        <p>{NEXT_FORECAST_START_UNKNOWN}</p>
      )}
      <div className={styles.actions}>
        {onStartSimulation && (
          <button type="button" className={styles.simButton} onClick={onStartSimulation}>
            출근 시간대 시뮬레이션 체험하기
          </button>
        )}
        <Link to="/report" className={styles.reportLink}>
          누적 무좌석 현황 · 백테스트 리포트 보기 →
        </Link>
      </div>
    </Notice>
  );
}
