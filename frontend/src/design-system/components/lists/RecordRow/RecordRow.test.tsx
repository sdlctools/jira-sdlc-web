import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import List from "@mui/material/List";

import RecordRow from "./RecordRow";

describe("RecordRow", () => {
  it("shows the name over its caption and description, then Open, the actions and the pick", () => {
    const open = vi.fn();
    const toggle = vi.fn();
    render(
      <List>
        <RecordRow
          name="Landing"
          caption="24 moves"
          description="Deep lines."
          primaryAction={{ label: "Open", onClick: open }}
          actions={<button>Download</button>}
          pick={{ checked: false, onToggle: toggle, label: "Pick Landing" }}
          testId="probe"
        />
      </List>,
    );
    expect(screen.getByTestId("probe-name")).toHaveAttribute("dir", "auto");
    expect(screen.getByTestId("probe")).toHaveTextContent("Landing24 movesDeep lines.OpenDownload");
    fireEvent.click(screen.getByTestId("probe-open"));
    expect(open).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("checkbox", { name: "Pick Landing" }));
    expect(toggle).toHaveBeenCalledTimes(1);
  });

  it("takes its parts' own test ids and names Open for its row", () => {
    render(
      <List>
        <RecordRow
          name="Landing"
          description="Deep lines."
          primaryAction={{ label: "Open", ariaLabel: "Open Landing", onClick: () => {} }}
          pick={{ checked: false, onToggle: () => {}, label: "Pick Landing" }}
          openTestId="old-open"
          pickTestId="old-pick"
          descriptionTestId="old-description"
          testId="probe"
        />
      </List>,
    );
    expect(screen.getByTestId("old-open")).toBe(screen.getByRole("button", { name: "Open Landing" }));
    expect(screen.getByTestId("old-pick")).toContainElement(screen.getByRole("checkbox", { name: "Pick Landing" }));
    expect(screen.getByTestId("old-description")).toHaveTextContent("Deep lines.");
  });

  it("opens by a link, and leaves out what it is not given", () => {
    render(
      <List>
        <RecordRow name="Quarterly" primaryAction={{ label: "Open", link: { href: "/r/1" } }} testId="probe" />
      </List>,
    );
    expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/r/1");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});
