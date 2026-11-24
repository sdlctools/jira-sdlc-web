import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import ShareBars from "./ShareBars";

describe("ShareBars", () => {
  it("is a list named by its label, every figure as text", async () => {
    render(
      <ShareBars
        label="Issues by project"
        items={[{ id: "a", label: "Chess", value: 266, percent: 26.7, slot: 1 }, { id: "b", label: "Jira", value: 264, percent: 26.5 }]}
        testId="s"
      />,
    );
    const list = screen.getByRole("list", { name: "Issues by project" });
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByTestId("s-row-a")).toHaveTextContent("Chess266 · 27%");
    await expectNoAxeViolations(list.parentElement!);
  });
});
