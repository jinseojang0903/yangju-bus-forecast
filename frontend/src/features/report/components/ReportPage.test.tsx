import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ReportSummaryResponse } from "../../../api/types";
import { errorBody, mockFetch } from "../../../test/mockFetch";
import { renderApp } from "../../../test/render";

const sampleReport: ReportSummaryResponse = {
  stationId: "235000392",
  stationName: "덕현초교.덕고개",
  rulesVersion: "2026-10-06.1",
  isSampleData: true,
  periodStart: "2026-10-08",
  periodEnd: "2026-10-21",
  timeBins: [
    {
      routeId: "235000092",
      routeName: "G1300",
      timeBin: "06:00",
      totalTrips: 18,
      confirmedTrips: 16,
      zeroSeatTrips: 1,
      zeroSeatRate: 0.0625,
      unconfirmedRate: 0.1111,
      isLowSample: true,
    },
    {
      routeId: "235000092",
      routeName: "G1300",
      timeBin: "07:30",
      totalTrips: 38,
      confirmedTrips: 36,
      zeroSeatTrips: 29,
      zeroSeatRate: 0.8056,
      unconfirmedRate: 0.0526,
      isLowSample: false,
    },
    {
      routeId: "235000123",
      routeName: "1306",
      timeBin: "07:30",
      totalTrips: 28,
      confirmedTrips: 27,
      zeroSeatTrips: 7,
      zeroSeatRate: 0.2593,
      unconfirmedRate: 0.0357,
      isLowSample: false,
    },
  ],
  backtest: [
    {
      leadTimeMin: 10,
      routeName: "G1300",
      targets: 164,
      probabilityCoverage: 0.8415,
      caseMethod: {
        tp: 59,
        fn: 13,
        fp: 12,
        tn: 54,
        precision: 0.831,
        recall: 0.8194,
        brier: 0.142,
      },
      simpleMethod: {
        tp: 24,
        fn: 48,
        fp: 4,
        tn: 62,
        precision: 0.8571,
        recall: 0.3333,
        brier: 0.377,
      },
      baselineBrier: 0.249,
    },
  ],
  publishCriteria: {
    fieldMatchMin: 0.9,
    calibrationErrorMaxPp: 10.0,
    alertRecallMin: 0.8,
    alertPrecisionMin: 0.8,
  },
};

describe("ReportPage", () => {
  it("30분대 무좌석 현황, 표본 부족 배지, 노선 탭 전환, 방법 A/B 백테스트 비교를 표시한다", async () => {
    mockFetch([{ path: "/api/v1/reports/summary", body: sampleReport }]);
    const { user } = renderApp("/report");

    expect(
      await screen.findByRole("heading", { name: "무좌석 현황 · 백테스트 리포트" }),
    ).toBeInTheDocument();
    expect(screen.getByText("시연용 샘플 집계")).toBeInTheDocument();
    expect(screen.getByText("표본 부족")).toBeInTheDocument();
    expect(screen.getByText("81%")).toBeInTheDocument();
    expect(screen.getByText("G1300 · 도착 10분 전")).toBeInTheDocument();
    expect(screen.getByText("0.142")).toBeInTheDocument();
    expect(screen.getByText("0.377")).toBeInTheDocument();

    // 1306 탭으로 전환하면 1306 시간대 비율이 보인다
    await user.click(screen.getByRole("tab", { name: "1306" }));
    expect(screen.getByText("26%")).toBeInTheDocument();
  });

  it("리포트 API 가 실패하면 오류 안내와 다시 시도 버튼을 보여 준다", async () => {
    mockFetch([
      {
        path: "/api/v1/reports/summary",
        status: 500,
        body: errorBody("INTERNAL_ERROR", "서버 오류"),
      },
    ]);
    renderApp("/report");

    expect(await screen.findByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });
});
