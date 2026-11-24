import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createTheme, ThemeProvider } from "@mui/material/styles";

import { expectNoAxeViolations } from "../../../../test/axe";
import SplitPanes from "./SplitPanes";

const renderPanes = (props: Partial<Parameters<typeof SplitPanes>[0]> = {}, direction: "ltr" | "rtl" = "ltr") =>
  render(
    <ThemeProvider theme={createTheme({ direction })}>
      <div dir={direction} style={{ width: 1000, height: 400 }}>
        <SplitPanes
          start={<p>Start pane</p>}
          middle={<p>Middle pane</p>}
          end={<p>End pane</p>}
          startSeparatorLabel="Resize start pane"
          endSeparatorLabel="Resize end pane"
          testId="probe"
          {...props}
        />
      </div>
    </ThemeProvider>,
  );

describe("SplitPanes", () => {
  it("renders three panes split by named vertical separators", async () => {
    renderPanes();
    expect(screen.getByText("Start pane")).toBeInTheDocument();
    expect(screen.getByText("Middle pane")).toBeInTheDocument();
    expect(screen.getByText("End pane")).toBeInTheDocument();
    const startSep = screen.getByRole("separator", { name: "Resize start pane" });
    expect(startSep).toHaveAttribute("aria-orientation", "vertical");
    expect(startSep).toHaveAttribute("aria-valuenow", "280");
    expect(screen.getByRole("separator", { name: "Resize end pane" })).toHaveAttribute("aria-valuenow", "380");
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("renders two panes without an end", () => {
    renderPanes({ end: undefined });
    expect(screen.queryByRole("separator", { name: "Resize end pane" })).toBeNull();
    expect(screen.queryByText("End pane")).toBeNull();
  });

  it("moves the start separator by keyboard in LTR (16 px, 64 px with Shift)", async () => {
    const user = userEvent.setup();
    renderPanes();
    const sep = screen.getByRole("separator", { name: "Resize start pane" });
    sep.focus();
    await user.keyboard("{ArrowRight}");
    expect(sep).toHaveAttribute("aria-valuenow", "296");
    await user.keyboard("{Shift>}{ArrowRight}{/Shift}");
    expect(sep).toHaveAttribute("aria-valuenow", "360");
    await user.keyboard("{ArrowLeft}");
    expect(sep).toHaveAttribute("aria-valuenow", "344");
  });

  it("moves the end separator by keyboard in LTR (right narrows the end pane)", async () => {
    const user = userEvent.setup();
    renderPanes();
    const sep = screen.getByRole("separator", { name: "Resize end pane" });
    sep.focus();
    await user.keyboard("{ArrowRight}");
    expect(sep).toHaveAttribute("aria-valuenow", "364");
    await user.keyboard("{ArrowLeft}");
    expect(sep).toHaveAttribute("aria-valuenow", "380");
  });

  it("follows the visual side in RTL: ArrowLeft widens the start pane", async () => {
    const user = userEvent.setup();
    renderPanes({}, "rtl");
    const startSep = screen.getByRole("separator", { name: "Resize start pane" });
    startSep.focus();
    await user.keyboard("{ArrowLeft}");
    expect(startSep).toHaveAttribute("aria-valuenow", "296");
    await user.keyboard("{ArrowRight}");
    expect(startSep).toHaveAttribute("aria-valuenow", "280");

    const endSep = screen.getByRole("separator", { name: "Resize end pane" });
    endSep.focus();
    await user.keyboard("{ArrowRight}");
    expect(endSep).toHaveAttribute("aria-valuenow", "396");
  });

  it("holds the minimum width", async () => {
    const user = userEvent.setup();
    renderPanes({ startWidth: 176 });
    const sep = screen.getByRole("separator", { name: "Resize start pane" });
    sep.focus();
    await user.keyboard("{ArrowLeft}");
    await user.keyboard("{ArrowLeft}");
    expect(sep).toHaveAttribute("aria-valuenow", "160");
  });

  it("moves a separator by pointer drag", () => {
    renderPanes();
    const sep = screen.getByRole("separator", { name: "Resize start pane" });
    fireEvent.pointerDown(sep, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(sep, { clientX: 340, pointerId: 1 });
    expect(sep).toHaveAttribute("aria-valuenow", "320");
    fireEvent.pointerUp(sep, { pointerId: 1 });
    fireEvent.pointerMove(sep, { clientX: 500, pointerId: 1 });
    expect(sep).toHaveAttribute("aria-valuenow", "320");
  });

  it("stores widths under storageKey and reads them back", async () => {
    const user = userEvent.setup();
    const first = renderPanes({ storageKey: "probe-panes" });
    const sep = screen.getByRole("separator", { name: "Resize start pane" });
    sep.focus();
    await user.keyboard("{ArrowRight}");
    expect(JSON.parse(localStorage.getItem("probe-panes") ?? "{}")).toEqual({ start: 296, end: 380 });
    first.unmount();

    renderPanes({ storageKey: "probe-panes" });
    expect(screen.getByRole("separator", { name: "Resize start pane" })).toHaveAttribute("aria-valuenow", "296");
  });
});
