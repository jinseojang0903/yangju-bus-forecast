import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DemoScenarioSwitcher } from "./DemoScenarioSwitcher";

describe("DemoScenarioSwitcher", () => {
  it("현재 시나리오를 강조하고 다른 시나리오 클릭 시 콜백을 호출한다", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<DemoScenarioSwitcher activeScenario="status_stale" onSelect={onSelect} />);

    // <details> 열기
    await user.click(screen.getByText("시연 시나리오 체험"));

    expect(screen.getByRole("button", { name: "정보 오래됨" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "근거 부족" }));
    expect(onSelect).toHaveBeenCalledWith("status_insufficient_cases");
  });
});
