import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import IssueTypeIcon from "./IssueTypeIcon";
import { TYPES } from "./fixtures";

describe("IssueTypeIcon", () => {
  it("marks each type as Jira does, whatever the board's spelling, and any other type as a page", () => {
    const looks = TYPES.map((type) => {
      const { unmount } = render(<IssueTypeIcon type={type} testId="i" />);
      const look = screen.getByTestId("i").getAttribute("data-look");
      unmount();
      return look;
    });
    expect(looks).toEqual(["epic", "story", "task", "bug", "subtask", "subtask", "other"]);
  });

  it("is decorative: the type's words are beside it", () => {
    render(<IssueTypeIcon type="Epic" testId="i" />);
    expect(screen.getByTestId("i")).toHaveAttribute("aria-hidden", "true");
  });
});
