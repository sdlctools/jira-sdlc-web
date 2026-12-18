import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import ClampedContent from "./ClampedContent";

/** jsdom lays nothing out: every element's scrollHeight is what the test says. */
function stubHeight(px: number) {
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(px);
}

describe("ClampedContent", () => {
  beforeEach(() => stubHeight(0));
  afterEach(() => vi.restoreAllMocks());

  it("shows short content whole, with no button", () => {
    stubHeight(110);
    render(<ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" testId="probe">short</ClampedContent>);
    expect(screen.getByTestId("probe")).toHaveAttribute("data-clamped", "false");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("clamps tall content and opens it in place, by keyboard too", async () => {
    stubHeight(400);
    const user = userEvent.setup();
    render(<ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" testId="probe"><p>tall text</p></ClampedContent>);
    const root = screen.getByTestId("probe");
    expect(root).toHaveAttribute("data-clamped", "true");
    // Clamped, still in the page: find in page and a screen reader reach it.
    expect(screen.getByText("tall text")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "Show more" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("aria-controls", screen.getByTestId("probe-content").id);
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(root).toHaveAttribute("data-clamped", "false");
    expect(screen.getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
  });

  it("starts open when asked, and follows a controlled state", async () => {
    stubHeight(400);
    const onChange = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(
      <ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" defaultExpanded testId="probe">x</ClampedContent>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("data-clamped", "false");
    rerender(<ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" expanded={false} onExpandedChange={onChange} testId="probe">x</ClampedContent>);
    expect(screen.getByTestId("probe")).toHaveAttribute("data-clamped", "true");
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(onChange).toHaveBeenCalledWith(true);
    expect(screen.getByTestId("probe")).toHaveAttribute("data-clamped", "true"); // the owner decides
  });
});
