import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../test/axe";
import ConversationGrid from "./ConversationGrid";
import { TILES, WAITING_TILE } from "./fixtures";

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

  it("marks a tile that waits on the user: its edge, its mark, the ask's first line, its cards' region by id", async () => {
    const tiles = [TILES[1], { ...WAITING_TILE, cards: <button type="button">Allow</button> }];
    render(<ConversationGrid tiles={tiles} onOpen={() => undefined} {...props} testId="g" />);
    const waiting = screen.getByTestId("g-104");
    expect(waiting).toHaveAttribute("data-attention", "true");
    expect(waiting).toHaveStyle({ borderInlineStartWidth: "4px", borderInlineStartStyle: "solid" });
    expect(within(waiting).getByRole("img", { name: "Waits on an ask" })).toBeInTheDocument();
    expect(screen.getByTestId("g-104-attention-line")).toHaveTextContent("Bash: Run the frontend's tests");
    const cards = screen.getByTestId("g-104-cards");
    expect(cards).toHaveAttribute("id", "frontend-asks");
    expect(cards).toHaveAttribute("tabindex", "-1");
    expect(within(cards).getByRole("button", { name: "Allow" })).toBeInTheDocument();
    cards.focus();
    expect(cards).toHaveFocus();
    // A tile that waits on nothing is not marked.
    expect(screen.getByTestId("g-102")).not.toHaveAttribute("data-attention");
    expect(screen.queryByTestId("g-102-attention")).toBeNull();
    await expectNoAxeViolations(screen.getByRole("list"));
  });
});
