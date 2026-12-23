import { useQuery } from "@tanstack/react-query";
import { getReportSummary } from "../../../api/endpoints";
import { queryKeys } from "../../../api/queryKeys";

/** 무좌석 현황 및 백테스트 요약 리포트(F10). */
export function useReportSummary() {
  return useQuery({
    queryKey: queryKeys.reportSummary(),
    queryFn: ({ signal }) => getReportSummary(signal),
    staleTime: 60_000,
  });
}
