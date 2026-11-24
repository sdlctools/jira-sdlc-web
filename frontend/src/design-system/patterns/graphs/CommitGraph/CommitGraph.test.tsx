import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import CommitGraph from "./CommitGraph";
import type { GraphCommit } from "./layout";

const c = (id: string, parents: string[], subject: string): GraphCommit => ({ id: `${id}000`, sha: id, parents: parents.map((p) => `${p}000`), refs: [], subject });
const HISTORY = [
  c("m2", ["m1", "e"], "Merge t-2: Two"),
  c("e", ["d"], "e: second of two"),
  c("d", ["m1"], "d: first of two"),
  c("m1", ["a", "b"], "Merge t-1: One"),
  c("b", ["a"], "b: the one"),
  c("a", [], "a: base"),
];
const branchName = (merge: GraphCommit) => /^Merge (\S+):/.exec(merge.subject)?.[1];
const base = { trunkLabel: "main", branchName, label: "Commits", hint: "Up and down move.", lanesLabel: "Branches", emptyLabel: "No commits.", testId: "probe" };

describe("CommitGraph", () => {
  it("lists every commit newest first with its sha, names the lanes, and selects the newest", async () => {
    render(<CommitGraph commits={HISTORY} title="History" caption="6 commits" {...base} />);
    const list = screen.getByRole("list", { name: "Commits" });
    expect(list).toHaveAccessibleDescription("Up and down move.");
    const rows = screen.getAllByRole("button");
    expect(rows.map((row) => row.textContent)).toEqual(HISTORY.map((commit) => `${commit.subject}${commit.sha}`));
    expect(rows[0]).toHaveAttribute("aria-pressed", "true");
    expect(rows[0]).toHaveAttribute("tabindex", "0");
    expect(rows[1]).toHaveAttribute("tabindex", "-1");
    const lanes = screen.getByRole("list", { name: "Branches" });
    expect(lanes).toHaveTextContent("main");
    expect(lanes).toHaveTextContent("t-1");
    expect(lanes).toHaveTextContent("t-2");
    expect(screen.getByRole("heading", { name: "History" })).toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("moves the selection with the keys and shows the selected commit's details", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<CommitGraph commits={HISTORY} details={(commit) => `Selected ${commit.sha}`} onSelect={onSelect} {...base} />);
    expect(screen.getByTestId("probe-details")).toHaveTextContent("Selected m2");
    await user.click(screen.getByTestId("probe-row-e"));
    expect(screen.getByTestId("probe-details")).toHaveTextContent("Selected e");
    await user.keyboard("{ArrowDown}");
    expect(screen.getByTestId("probe-row-d")).toHaveFocus();
    expect(screen.getByTestId("probe-row-d")).toHaveAttribute("aria-pressed", "true");
    await user.keyboard("{End}");
    expect(screen.getByTestId("probe-row-a")).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByTestId("probe-row-a")).toHaveFocus();
    await user.keyboard("{Home}");
    expect(screen.getByTestId("probe-row-m2")).toHaveFocus();
    expect(onSelect.mock.calls.map(([id]) => id)).toEqual(["e000", "d000", "a000", "a000", "m2000"]);
  });

  it("follows a controlled selection and shows a row's extra", () => {
    render(<CommitGraph commits={HISTORY} selected="b000" rowExtra={(commit) => (commit.parents.length > 1 ? <span>merge</span> : null)} {...base} />);
    expect(screen.getByTestId("probe-row-b")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("probe-row-m1")).toHaveTextContent("merge");
  });

  it("says so with no commits", () => {
    render(<CommitGraph commits={[]} {...base} />);
    expect(screen.getByTestId("probe-empty")).toHaveTextContent("No commits.");
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("requires its names", () => {
    // @ts-expect-error: the list is named by `label`, the keys told by `hint`
    render(<CommitGraph commits={[]} trunkLabel="main" lanesLabel="B" emptyLabel="None" testId="probe" />);
    expect(screen.getByTestId("probe")).toBeInTheDocument();
  });
});
