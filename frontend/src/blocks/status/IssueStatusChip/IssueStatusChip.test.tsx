import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import IssueStatusChip from "./IssueStatusChip";
import { STATUSES } from "./fixtures";

describe("IssueStatusChip", () => {
  it("shows the board's own words", () => {
    for (const status of STATUSES) {
      const { unmount } = render(<IssueStatusChip status={status} testId="s" />);
      expect(screen.getByTestId("s")).toHaveTextContent(status);
      unmount();
    }
  });
});
