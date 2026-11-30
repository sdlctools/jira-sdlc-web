import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import ExpandableRow from "./ExpandableRow";

function Probe({ initial = false }: { initial?: boolean }) {
  const [open, setOpen] = useState(initial);
  return (
    <ExpandableRow badge={2} title="The numbers" meta={<span>Done</span>} preview="Revenue grew, but…" trailing={<span>2 / 3</span>}
      tone="error" expanded={open} onChange={setOpen} testId="probe">
      <p>The whole segment.</p>
    </ExpandableRow>
  );
}

describe("ExpandableRow", () => {
  it("is a heading whose button opens and closes the item's region", async () => {
    render(<Probe />);
    const heading = screen.getByRole("heading", { level: 3 });
    const button = screen.getByRole("button", { name: /The numbers/ });
    expect(heading).toContainElement(button);
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveTextContent("The numbersDoneRevenue grew, but…2 / 3");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("region")).toHaveTextContent("The whole segment.");
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("starts open when asked, and takes another heading level", () => {
    render(
      <ExpandableRow title="T" expanded onChange={() => undefined} headingLevel={4} testId="p4"><p>Body</p></ExpandableRow>,
    );
    expect(screen.getByRole("heading", { level: 4 })).toBeInTheDocument();
    expect(screen.getByTestId("p4-summary")).toHaveAttribute("aria-expanded", "true");
  });

  it("puts its figures on a line of their own outside the button, where a link is allowed", async () => {
    render(
      <ExpandableRow title="Run 7" meta={<span>Done</span>} figures={<><span>12 turns</span><a href="https://example.com/pull/1">#1</a></>}
        expanded={false} onChange={() => undefined} headingLevel={2} testId="pf">
        <p>Body</p>
      </ExpandableRow>,
    );
    const button = screen.getByRole("button", { name: /Run 7/ });
    const figures = screen.getByTestId("pf-figures");
    expect(screen.getByRole("heading", { level: 2 })).toContainElement(button);
    expect(button).not.toContainElement(figures);
    expect(figures).toHaveTextContent("12 turns#1");
    expect(screen.getByRole("link", { name: "#1" })).toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("pf"));
  });
});
