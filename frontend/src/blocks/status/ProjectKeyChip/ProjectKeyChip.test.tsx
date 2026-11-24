import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../test/axe";
import ProjectKeyChip from "./ProjectKeyChip";

describe("ProjectKeyChip", () => {
  it("shows the key, named by the project", async () => {
    render(<ProjectKeyChip projectKey="JST" name="Jira SDLC toolkit" slot={2} testId="k" />);
    const chip = screen.getByTestId("k");
    expect(chip).toHaveTextContent("JST");
    expect(chip).toHaveAccessibleName("Jira SDLC toolkit");
    await expectNoAxeViolations(chip.parentElement!);
  });
});
