import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import FileInputButton from "./FileInputButton";

describe("FileInputButton", () => {
  it("offers the accepted types through a hidden input inside the button", () => {
    render(<FileInputButton label="Choose" accept={[".csv", ".zip"]} onFiles={() => {}} testId="probe" />);
    const input = screen.getByTestId("probe-input") as HTMLInputElement;
    expect(input.type).toBe("file");
    expect(input.accept).toBe(".csv,.zip");
    expect(input.hidden).toBe(true);
    expect(screen.getByTestId("probe")).toContainElement(input);
  });

  it("hands over the files picked, then empties the input so the same file reads again", () => {
    const onFiles = vi.fn();
    render(<FileInputButton label="Choose" accept=".csv" onFiles={onFiles} testId="probe" />);
    const input = screen.getByTestId("probe-input") as HTMLInputElement;
    const file = new File(["1. e4 *"], "order.csv");
    fireEvent.change(input, { target: { files: [file] } });
    expect(onFiles).toHaveBeenCalledWith([file]);
    expect(input.value).toBe("");
  });

  it("names its input by a test id of the screen's own, when given one", () => {
    render(<FileInputButton label="Choose" accept=".zip" onFiles={() => {}} testId="probe" inputTestId="old-input" />);
    expect(screen.queryByTestId("probe-input")).toBeNull();
    expect(screen.getByTestId("probe")).toContainElement(screen.getByTestId("old-input"));
  });

  it("does nothing when the pick is cancelled", () => {
    const onFiles = vi.fn();
    render(<FileInputButton label="Choose" accept=".csv" onFiles={onFiles} testId="probe" />);
    fireEvent.change(screen.getByTestId("probe-input"), { target: { files: [] } });
    expect(onFiles).not.toHaveBeenCalled();
  });

  it("is its icon alone in a narrow place, still named by its label", () => {
    const onFiles = vi.fn();
    render(<FileInputButton label="Add pictures" accept=".png" onFiles={onFiles} iconOnly testId="probe" />);
    expect(screen.getByTestId("probe")).toHaveAccessibleName("Add pictures");
    const file = new File(["x"], "a.png");
    fireEvent.change(screen.getByTestId("probe-input"), { target: { files: [file] } });
    expect(onFiles).toHaveBeenCalledWith([file]);
  });
});
