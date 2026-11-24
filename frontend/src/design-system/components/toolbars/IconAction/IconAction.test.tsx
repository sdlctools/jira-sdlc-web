import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Link as RouterLink } from "react-router";

import IconAction from "./IconAction";

describe("IconAction", () => {
  it("is a button named by its tooltip's words", () => {
    const onClick = vi.fn();
    render(
      <IconAction label="Download" onClick={onClick} testId="probe">
        <svg />
      </IconAction>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("probe")).not.toHaveAttribute("aria-pressed");
  });

  it("sits in a span, so a disabled one still has something to hover", () => {
    render(
      <IconAction label="Download" disabled testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toBeDisabled();
    expect(screen.getByTestId("probe").parentElement?.tagName).toBe("SPAN");
  });

  it("is a toggle when pressed is given: aria-pressed, and primary while pressed", () => {
    const { rerender } = render(
      <IconAction label="Show moves" pressed={false} testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-pressed", "false");
    rerender(
      <IconAction label="Show moves" pressed testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("probe").className).toMatch(/colorPrimary/);
  });

  it("is a real link when given one", () => {
    render(
      <MemoryRouter>
        <IconAction label="Report" link={{ component: RouterLink, to: "/jobs/x" }} testId="probe">
          <svg />
        </IconAction>
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "Report" })).toHaveAttribute("href", "/jobs/x");
  });

  it("says it opens a menu, and whether it is open", () => {
    const { rerender } = render(
      <IconAction label="Orders" popupOpen={false} testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-haspopup", "menu");
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-expanded", "false");
    rerender(
      <IconAction label="Orders" popupOpen testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-expanded", "true");
  });
  it("says what it opens: a menu by default, a dialog when asked", () => {
    const { rerender } = render(
      <IconAction label="More" popupOpen={false} testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-haspopup", "menu");
    rerender(
      <IconAction label="Sync settings" popupOpen popupKind="dialog" testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-haspopup", "dialog");
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-expanded", "true");
  });
  it("says whether the region it discloses is open, opening no popup", () => {
    const { rerender } = render(
      <IconAction label="Show filters" expanded={false} testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("probe")).not.toHaveAttribute("aria-haspopup");
    rerender(
      <IconAction label="Hide filters" expanded testId="probe">
        <svg />
      </IconAction>,
    );
    expect(screen.getByTestId("probe")).toHaveAttribute("aria-expanded", "true");
  });
});
