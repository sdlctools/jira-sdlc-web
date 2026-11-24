import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import List from "@mui/material/List";

import FolderRow from "./FolderRow";

describe("FolderRow", () => {
  it("opens from the name, and keeps its actions out of the open button", () => {
    const onOpen = vi.fn();
    const onDelete = vi.fn();
    render(
      <List>
        <FolderRow name="Projects" count="12 orders" onOpen={onOpen} actions={<button onClick={onDelete}>Delete</button>} testId="probe" />
      </List>,
    );
    expect(screen.getByTestId("probe-open")).toHaveTextContent("Projects12 orders");
    expect(screen.getByTestId("probe-open")).not.toContainElement(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("probe-open"));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("takes its open button's own test id", () => {
    render(
      <List>
        <FolderRow name="Projects" onOpen={() => {}} openTestId="old-open" testId="probe" />
      </List>,
    );
    expect(screen.getByTestId("old-open")).toHaveTextContent("Projects");
    expect(screen.queryByTestId("probe-open")).toBeNull();
  });

  it("is a real link when given one", () => {
    render(
      <List>
        <FolderRow name="Projects" link={{ href: "/f/1" }} testId="probe" />
      </List>,
    );
    expect(screen.getByTestId("probe-open")).toHaveAttribute("href", "/f/1");
    expect(screen.queryByTestId("probe-actions")).toBeNull();
  });
});
