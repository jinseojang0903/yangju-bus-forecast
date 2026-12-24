import { useId, useState } from "react";
import type { BacktestLeadComparison, TimeBinNoSeatItem } from "../../../api/types";
import { ErrorMessage } from "../../../components/ErrorMessage";
import { Notice } from "../../../components/Notice";
import { cx } from "../../../lib/classNames";
import { useReportSummary } from "../hooks/useReportSummary";
import styles from "./ReportPage.module.css";

function formatPercent(value: number | null): string {
  if (value === null) return "-";
  return `${Math.round(value * 100)}%`;
}

function formatBrier(value: number | null): string {
  if (value === null) return "-";
  return value.toFixed(3);
}

function barToneClass(item: TimeBinNoSeatItem): string {
  if (item.isLowSample || item.zeroSeatRate === null) return styles.toneMuted;
  if (item.zeroSeatRate >= 0.7) return styles.toneHigh;
  if (item.zeroSeatRate >= 0.3) return styles.toneMedium;
  return styles.toneLow;
}

/** 30분대 무좌석 도착 현황 및 방법 A vs 방법 B 백테스트 리포트(/report, F10). */
export function ReportPage() {
  const titleId = useId();
  const kpiId = useId();
  const heatmapId = useId();
  const backtestId = useId();
  const criteriaId = useId();

  const { data, error, isPending, refetch } = useReportSummary();
  const [selectedRoute, setSelectedRoute] = useState<string | null>(null);

  if (isPending) {
    return (
      <p className={styles.loading} aria-live="polite">
        리포트를 불러오는 중…
      </p>
    );
  }

  if (!data) {
    return (
      <ErrorMessage
        error={error}
        onRetry={() => {
          void refetch();
        }}
      />
    );
  }

  const routeNames = Array.from(new Set(data.timeBins.map((bin) => bin.routeName)));
  const activeRoute =
    selectedRoute && routeNames.includes(selectedRoute) ? selectedRoute : (routeNames[0] ?? null);
  const routeBins = activeRoute ? data.timeBins.filter((bin) => bin.routeName === activeRoute) : [];

  const totalConfirmedTrips = data.timeBins.reduce((sum, bin) => sum + bin.confirmedTrips, 0);
  const validRateBins = data.timeBins.filter(
    (bin) => !bin.isLowSample && bin.zeroSeatRate !== null,
  );
  const peakBin =
    validRateBins.length > 0
      ? validRateBins.reduce((best, cur) =>
          (cur.zeroSeatRate ?? 0) > (best.zeroSeatRate ?? 0) ? cur : best,
        )
      : null;
  const recalls = data.backtest
    .map((item) => item.caseMethod.recall)
    .filter((value): value is number => value !== null);
  const bestRecall = recalls.length > 0 ? Math.max(...recalls) : null;
  const totalTargets = data.backtest.reduce((sum, item) => sum + item.targets, 0);

  return (
    <div className={styles.page}>
      <section className={styles.heroCard} aria-labelledby={titleId}>
        <div className={styles.heroTop}>
          <span className={styles.dataBadge}>
            {data.isSampleData ? "샘플 집계" : "실데이터 DB 집계"}
          </span>
          <span className={styles.rulesTag}>규칙 {data.rulesVersion}</span>
        </div>
        <h1 id={titleId} className={styles.title}>
          무좌석 현황 · 백테스트 리포트
        </h1>
        <p className={styles.meta}>
          {data.stationName} 기준 · 집계 기간 {data.periodStart} ~ {data.periodEnd}
        </p>
        {data.isSampleData && (
          <Notice tone="info" title="시연용 샘플 집계">
            <p>
              현재 데모 모드(FAKE_DATA)로 동작 중이며, 실제 DB가 연결되면 수집·평가 테이블의 실측
              집계가 자동으로 표시됩니다.
            </p>
          </Notice>
        )}
      </section>

      <section aria-labelledby={kpiId} className={styles.kpiSection}>
        <h2 id={kpiId} className={styles.visuallyHidden}>
          핵심 지표 요약
        </h2>
        <dl className={styles.kpiGrid}>
          <div className={styles.kpiCard}>
            <dt className={styles.kpiLabel}>분석 운행 편수</dt>
            <dd className={styles.kpiValue}>{totalConfirmedTrips.toLocaleString("ko-KR")}회</dd>
            <p className={styles.kpiSub}>유효 관측 라벨 확정 기준</p>
          </div>
          <div className={styles.kpiCard}>
            <dt className={styles.kpiLabel}>최고 무좌석 시간대</dt>
            <dd className={cx(styles.kpiValue, peakBin && styles.kpiDanger)}>
              {peakBin
                ? `${peakBin.timeBin}대 (${Math.round((peakBin.zeroSeatRate ?? 0) * 100)}%)`
                : "표본 누적 중"}
            </dd>
            <p className={styles.kpiSub}>
              {peakBin ? `${peakBin.routeName} 노선 기준` : "유효 표본 20건 이상 기준"}
            </p>
          </div>
          <div className={styles.kpiCard}>
            <dt className={styles.kpiLabel}>방법 B 최고 재현율</dt>
            <dd className={cx(styles.kpiValue, styles.kpiPrimary)}>
              {bestRecall !== null ? `재현율 ${Math.round(bestRecall * 100)}%` : "-"}
            </dd>
            <p className={styles.kpiSub}>사례 검색 기반 조기 경보</p>
          </div>
          <div className={styles.kpiCard}>
            <dt className={styles.kpiLabel}>백테스트 평가 표본</dt>
            <dd className={styles.kpiValue}>
              {totalTargets > 0 ? `${totalTargets.toLocaleString("ko-KR")}건` : "-"}
            </dd>
            <p className={styles.kpiSub}>선행시간(5·10·15분) 합산</p>
          </div>
        </dl>
      </section>

      <section className={styles.card} aria-labelledby={heatmapId}>
        <div className={styles.sectionHeader}>
          <h2 id={heatmapId} className={styles.sectionTitle}>
            30분대별 무좌석 도착 비율
          </h2>
          {routeNames.length > 1 && (
            <div className={styles.tabs} role="tablist" aria-label="노선 선택">
              {routeNames.map((name) => (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  aria-selected={name === activeRoute}
                  className={cx(styles.tab, name === activeRoute && styles.tabActive)}
                  onClick={() => setSelectedRoute(name)}
                >
                  {name}
                </button>
              ))}
            </div>
          )}
        </div>
        {routeBins.length === 0 ? (
          <p className={styles.meta}>아직 집계된 30분대 운행 기록이 없어요.</p>
        ) : (
          <ul className={styles.binList}>
            {routeBins.map((bin) => {
              const pct = bin.zeroSeatRate !== null ? Math.round(bin.zeroSeatRate * 100) : 0;
              return (
                <li key={`${bin.routeId}-${bin.timeBin}`} className={styles.binRow}>
                  <span className={styles.binTime}>{bin.timeBin}</span>
                  <div className={styles.barTrack} aria-hidden="true">
                    <div
                      className={cx(styles.barFill, barToneClass(bin))}
                      style={{ width: `${Math.max(pct, bin.zeroSeatTrips > 0 ? 4 : 0)}%` }}
                    />
                  </div>
                  <span className={styles.binValue}>
                    <strong>{formatPercent(bin.zeroSeatRate)}</strong>
                    <span className={styles.binRatio}>
                      ({bin.zeroSeatTrips}/{bin.confirmedTrips})
                    </span>
                    {bin.isLowSample && <span className={styles.lowSampleBadge}>표본 부족</span>}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        <p className={styles.footnote}>
          유효 관측 운행이 20건 미만인 시간대는 회색(표본 부족)으로 표시합니다.
        </p>
      </section>

      <section className={styles.card} aria-labelledby={backtestId}>
        <h2 id={backtestId} className={styles.sectionTitle}>
          방법 A(단순 잔여석) vs 방법 B(사례 검색) 백테스트
        </h2>
        {data.backtest.length === 0 ? (
          <p className={styles.meta}>아직 백테스트 평가 결과가 없어요.</p>
        ) : (
          <div className={styles.leadList}>
            {data.backtest.map((item) => (
              <BacktestCard key={`${item.routeName}-${item.leadTimeMin}`} item={item} />
            ))}
          </div>
        )}
        <p className={styles.footnote}>
          Brier 점수는 낮을수록 확률 예측이 정확함을 뜻합니다. 방법 B는 도착 전 0석 위험을
          선행시간별로 조기 경보합니다.
        </p>
      </section>

      <section className={styles.card} aria-labelledby={criteriaId}>
        <h2 id={criteriaId} className={styles.sectionTitle}>
          예보 공개 기준 (사전 고정)
        </h2>
        <dl className={styles.criteriaList}>
          <div className={styles.criteriaItem}>
            <dt className={styles.criteriaLabel}>경보 재현율</dt>
            <dd className={styles.criteriaValue}>
              {Math.round(data.publishCriteria.alertRecallMin * 100)}% 이상
            </dd>
          </div>
          <div className={styles.criteriaItem}>
            <dt className={styles.criteriaLabel}>경보 정밀도</dt>
            <dd className={styles.criteriaValue}>
              {Math.round(data.publishCriteria.alertPrecisionMin * 100)}% 이상
            </dd>
          </div>
          <div className={styles.criteriaItem}>
            <dt className={styles.criteriaLabel}>보정 오차</dt>
            <dd className={styles.criteriaValue}>
              {data.publishCriteria.calibrationErrorMaxPp}%p 이하
            </dd>
          </div>
          <div className={styles.criteriaItem}>
            <dt className={styles.criteriaLabel}>현장 대조 일치율</dt>
            <dd className={styles.criteriaValue}>
              {Math.round(data.publishCriteria.fieldMatchMin * 100)}% 이상
            </dd>
          </div>
        </dl>
      </section>
    </div>
  );
}

function BacktestCard({ item }: { item: BacktestLeadComparison }) {
  return (
    <article className={styles.leadCard}>
      <div className={styles.leadHeader}>
        <h3 className={styles.leadTitle}>
          {item.routeName} · 도착 {item.leadTimeMin}분 전
        </h3>
        <span className={styles.coverage}>
          확률 제공률 {formatPercent(item.probabilityCoverage)} (n={item.targets})
        </span>
      </div>
      <table className={styles.metricsTable}>
        <thead>
          <tr>
            <th>방법</th>
            <th>재현율</th>
            <th>정밀도</th>
            <th>Brier ↓</th>
          </tr>
        </thead>
        <tbody>
          <tr className={styles.highlightRow}>
            <td className={styles.highlightMethod}>방법 B (사례 검색)</td>
            <td className={styles.highlightMethod}>{formatPercent(item.caseMethod.recall)}</td>
            <td className={styles.highlightMethod}>{formatPercent(item.caseMethod.precision)}</td>
            <td className={styles.highlightMethod}>{formatBrier(item.caseMethod.brier)}</td>
          </tr>
          <tr>
            <td>방법 A (단순 0석)</td>
            <td>{formatPercent(item.simpleMethod.recall)}</td>
            <td>{formatPercent(item.simpleMethod.precision)}</td>
            <td>{formatBrier(item.simpleMethod.brier)}</td>
          </tr>
          <tr>
            <td>기준선 (0석 비율)</td>
            <td>-</td>
            <td>-</td>
            <td>{formatBrier(item.baselineBrier)}</td>
          </tr>
        </tbody>
      </table>
    </article>
  );
}
