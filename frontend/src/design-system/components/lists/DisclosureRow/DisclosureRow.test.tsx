import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import DisclosureRow from "./DisclosureRow";

describe("DisclosureRow", () => {
  it("opens what it holds under it, by click and by keyboard", async () => {
    const user = userEvent.setup();
    render(<DisclosureRow title="backend/" meta={<span>12</span>} testId="probe"><p>a file</p></DisclosureRow>);
    const toggle = screen.getByRole("button", { name: "backend/ 12" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("a file")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveAttribute("aria-controls", screen.getByTestId("probe-region").id);
    expect(screen.getByText("a file")).toBeInTheDocument();
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(screen.queryByText("a file")).not.toBeInTheDocument();
  });

  it("starts open when asked, and follows a controlled state", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(<DisclosureRow title="report" defaultExpanded testId="probe">body</DisclosureRow>);
    expect(screen.getByText("body")).toBeInTheDocument();
    rerender(<DisclosureRow title="report" expanded={false} onExpandedChange={onChange} testId="probe">body</DisclosureRow>);
    expect(screen.queryByText("body")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "report" }));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("needs a title", () => {
    // @ts-expect-error: the row's words are its accessible name, required.
    render(<DisclosureRow testId="probe">body</DisclosureRow>);
  });
});
