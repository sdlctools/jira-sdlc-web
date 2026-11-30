import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../test/axe";
import ConversationGrid from "./ConversationGrid";
import { TILES } from "./fixtures";

const props = {
  openLabel: (tile: { name: string }) => `Open ${tile.name}'s transcript`,
  linesLabel: (tile: { name: string }) => `${tile.name}'s last lines`,
  noLinesLabel: "Nothing yet",
  emptyLabel: "No conversation yet",
  ariaLabel: "The job's conversations",
};

describe("ConversationGrid", () => {
  it("shows a tile per conversation: its name, role, state, figures and last lines", async () => {
    render(<ConversationGrid tiles={TILES} onOpen={() => undefined} {...props} testId="g" />);
    const grid = screen.getByRole("list", { name: "The job's conversations" });
    expect(within(grid).getAllByRole("listitem")).toHaveLength(3);
    const backend = screen.getByTestId("g-102");
    expect(within(backend).getByRole("heading", { name: "Backend" })).toBeInTheDocument();
    expect(screen.getByTestId("g-102-role")).toHaveTextContent("Reviewer");
    expect(screen.getByTestId("g-102-state")).toHaveTextContent("Running");
    expect(screen.getByTestId("g-102-figures")).toHaveTextContent("88,000 tokens · $0.31");
    const lines = screen.getByRole("log", { name: "Backend's last lines" });
    expect(lines).toHaveAttribute("aria-live", "polite");
    expect(within(lines).getByText("Grep: select_for_update")).toHaveAttribute("data-kind", "tool");
    expect(screen.getByRole("log", { name: "Plan step's last lines" })).toHaveAttribute("aria-live", "off");
    expect(screen.getByTestId("g-103-note")).toHaveTextContent("resumes at 18:00");
    expect(screen.getByTestId("g-103-lines")).toHaveTextContent("Nothing yet");
    await expectNoAxeViolations(grid);
  });

  it("shows the last lines only, and opens a tile's transcript", async () => {
    const onOpen = vi.fn();
    render(<ConversationGrid tiles={TILES} maxLines={2} onOpen={onOpen} {...props} testId="g" />);
    const plan = screen.getByTestId("g-101-lines");
    expect(within(plan).queryByText("Measuring the scope since 2026-11-01.")).toBeNull();
    expect(within(plan).getByText("Proposed 3 areas: backend, frontend, plugin.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Plan step's transcript" }));
    expect(onOpen).toHaveBeenCalledWith(101);
  });

  it("puts the screen's cards in their tile, and says so when there is no tile", () => {
    const tiles = [{ ...TILES[1], cards: <button type="button">Allow</button> }];
    const { rerender } = render(<ConversationGrid tiles={tiles} onOpen={() => undefined} {...props} testId="g" />);
    expect(within(screen.getByTestId("g-102")).getByRole("button", { name: "Allow" })).toBeInTheDocument();
    rerender(<ConversationGrid tiles={[]} onOpen={() => undefined} {...props} testId="g" />);
    expect(screen.getByTestId("g-empty")).toHaveTextContent("No conversation yet");
  });
});
