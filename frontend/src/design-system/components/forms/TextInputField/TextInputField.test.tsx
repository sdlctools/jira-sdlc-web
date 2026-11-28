import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import TextInputField from "./TextInputField";

function Host({ onChange }: { onChange: (value: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <TextInputField
      label="Font family"
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
      helperText="A CSS font stack."
      placeholder="Roboto, sans-serif"
      dir="ltr"
      testId="probe"
    />
  );
}

describe("TextInputField", () => {
  it("is named by its label, described by its caption, and reports what is typed", async () => {
    const onChange = vi.fn();
    render(<Host onChange={onChange} />);
    const input = screen.getByRole("textbox", { name: "Font family" });
    expect(input).toBe(screen.getByTestId("probe"));
    expect(input).toHaveAccessibleDescription("A CSS font stack.");
    expect(input).toHaveAttribute("placeholder", "Roboto, sans-serif");
    expect(input).toHaveAttribute("dir", "ltr");
    await userEvent.type(input, "Inter");
    expect(onChange).toHaveBeenLastCalledWith("Inter");
    expect(input).toHaveValue("Inter");
  });

  it("marks a value it does not take, and turns off", () => {
    const { rerender } = render(<TextInputField label="Id" value="Bad id" onChange={() => {}} error helperText="Lower-case words." testId="probe" />);
    expect(screen.getByRole("textbox", { name: "Id" })).toHaveAttribute("aria-invalid", "true");
    rerender(<TextInputField label="Id" value="ocean" onChange={() => {}} disabled testId="probe" />);
    expect(screen.getByRole("textbox", { name: "Id" })).toBeDisabled();
  });

  it("passes axe", async () => {
    render(<TextInputField label="Name" value="Ocean" onChange={() => {}} helperText="Its English name." testId="probe" />);
    await expectNoAxeViolations();
  });

  it("takes several lines, a number or a date — the value a string all the same", async () => {
    const onChange = vi.fn();
    const { rerender } = render(<TextInputField label="Summary" value={"One\nTwo"} onChange={onChange} multiline testId="summary" />);
    expect(screen.getByRole("textbox", { name: "Summary" }).tagName).toBe("TEXTAREA");
    rerender(<TextInputField label="Order" value="70" onChange={onChange} type="number" testId="order" />);
    expect(screen.getByRole("spinbutton", { name: "Order" })).toHaveValue(70);
    await userEvent.setup().type(screen.getByRole("spinbutton", { name: "Order" }), "1");
    expect(onChange).toHaveBeenLastCalledWith("701");
    rerender(<TextInputField label="Date" value="2026-09-14" onChange={onChange} type="date" testId="date" />);
    expect(screen.getByTestId("date")).toHaveAttribute("type", "date");
    expect(screen.getByTestId("date")).toHaveValue("2026-09-14");
    rerender(<TextInputField label="When" value="2026-09-14T10:30" onChange={onChange} type="datetime-local" testId="when" />);
    expect(screen.getByTestId("when")).toHaveAttribute("type", "datetime-local");
    expect(screen.getByTestId("when")).toHaveValue("2026-09-14T10:30");
  });
  it("a file to edit: more lines, monospace, never spell-checked", () => {
    render(<TextInputField label="File" value={"version: 1\n"} onChange={() => {}} multiline rows={12} monospace dir="ltr" testId="file" />);
    const input = screen.getByTestId("file");
    expect(input.tagName).toBe("TEXTAREA");
    expect(input).toHaveAttribute("spellcheck", "false");
    expect(input).toHaveAttribute("dir", "ltr");
  });

  it("can be read only, hands its element to the host and its keys first", async () => {
    const onKeyDown = vi.fn();
    const ref = { current: null as HTMLInputElement | HTMLTextAreaElement | null };
    render(<TextInputField label="Base" value={"a\nb"} onChange={() => {}} multiline readOnly inputRef={ref} onKeyDown={onKeyDown} testId="base" />);
    const box = screen.getByRole("textbox", { name: "Base" });
    expect(box).toHaveAttribute("readonly");
    expect(ref.current).toBe(box);
    await userEvent.type(box, "x");
    expect(box).toHaveValue("a\nb");
    expect(onKeyDown).toHaveBeenCalled();
  });
});
