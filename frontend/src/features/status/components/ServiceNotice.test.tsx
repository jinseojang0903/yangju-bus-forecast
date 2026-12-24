import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { SERVICE_OUTSIDE_TITLE, SERVICE_STATE_TEXT } from "../../../lib/labels";
import { ServiceNotice } from "./ServiceNotice";

describe("ServiceNotice", () => {
  it("outside_collection: 예보 시간이 아니라는 안내와 다음 예보 시작, 리포트 링크", () => {
    render(
      <MemoryRouter>
        <ServiceNotice
          service={{
            state: "outside_collection",
            message: "지금은 예보 시간이 아니에요",
            nextForecastStartAt: "2026-10-08T05:45:00+09:00",
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText(SERVICE_OUTSIDE_TITLE)).toBeInTheDocument();
    expect(screen.getByText(SERVICE_STATE_TEXT.outside_collection)).toBeInTheDocument();
    expect(screen.getByText("10월 8일(목) 05:45")).toBeInTheDocument();
    const reportLink = screen.getByRole("link", { name: /리포트 보기/ });
    expect(reportLink).toHaveAttribute("href", "/report");
  });

  it("outside_forecast_hours: 지금 예보할 버스가 없다는 안내", () => {
    render(
      <MemoryRouter>
        <ServiceNotice
          service={{
            state: "outside_forecast_hours",
            message: "지금은 예보 시간이 아니에요",
            nextForecastStartAt: "2026-10-08T05:45:00+09:00",
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText(SERVICE_OUTSIDE_TITLE)).toBeInTheDocument();
    expect(screen.getByText(SERVICE_STATE_TEXT.outside_forecast_hours)).toBeInTheDocument();
  });

  it("in_service 면 아무것도 그리지 않는다", () => {
    const { container } = render(
      <MemoryRouter>
        <ServiceNotice
          service={{ state: "in_service", message: null, nextForecastStartAt: null }}
        />
      </MemoryRouter>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("onStartSimulation 이 주어지면 출근 시간대 시뮬레이션 체험 버튼을 표시하고 클릭을 전달한다", async () => {
    const user = userEvent.setup();
    const onStartSimulation = vi.fn();
    render(
      <MemoryRouter>
        <ServiceNotice
          service={{
            state: "outside_collection",
            message: "지금은 예보 시간이 아니에요",
            nextForecastStartAt: "2026-10-08T05:45:00+09:00",
          }}
          onStartSimulation={onStartSimulation}
        />
      </MemoryRouter>,
    );

    await user.click(screen.getByRole("button", { name: "출근 시간대 시뮬레이션 체험하기" }));
    expect(onStartSimulation).toHaveBeenCalledTimes(1);
  });
});
