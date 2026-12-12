import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { IssueReview } from "../../api/review";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { hasUnsavedWork } from "../main/unsavedWork";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/review", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/review")>()),
  getIssueReview: vi.fn(),
  saveIssueReview: vi.fn(),
  approveIssue: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as reviewApi from "../../api/review";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "" } as unknown as Project;
const ISSUE: IssueReview = {
  key: "CTA-300", url: "https://cta.atlassian.net/browse/CTA-300", summary: "Blunder filter",
  description: "## Goal\n\nFilter **blunders** on the board.", kept: [], status: "To Do", type: "Story",
  updated: "2026-11-26T20:00:00.000+0200", approval: null, roles: { read: "executor", write: "assigner" }, read_only: "",
};
const URL = "/projects/cta/issues/CTA-300";

const setUp = (staff: boolean, issue: IssueReview = ISSUE) => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(reviewApi.getIssueReview).mockResolvedValue(issue);
};

beforeEach(() => vi.clearAllMocks());

describe("an issue's review", () => {
  it("shows the issue as Jira holds it, read only without staff", async () => {
    setUp(false);
    renderApp(URL);
    expect(await screen.findByRole("heading", { level: 1, name: "CTA-300" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toContain("CTA-300 — Issue review"));
    expect(reviewApi.getIssueReview).toHaveBeenCalledWith("cta", "CTA-300");
    expect(screen.getByTestId("issue-review-summary")).toHaveTextContent("Blunder filter");
    expect(screen.getByTestId("issue-review-facts")).toHaveTextContent("Story · To Do");
    expect(screen.getByRole("link", { name: "Open in Jira" })).toHaveAttribute("href", ISSUE.url);
    expect(screen.getByTestId("issue-review-approval")).toHaveTextContent("Not approved yet");
    expect(screen.getByTestId("issue-review-approval")).toHaveTextContent("the executor and the reviewer run whether or not it is given");
    // The description, drawn; no editor, no approve.
    expect(within(screen.getByTestId("issue-review-preview")).getByRole("heading", { name: "Goal" })).toBeInTheDocument();
    expect(screen.getByTestId("issue-review-staff-only")).toBeInTheDocument();
    expect(screen.queryByTestId("issue-review-summary-input")).not.toBeInTheDocument();
    expect(screen.queryByTestId("issue-review-approve")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "The project's instances" })).toHaveAttribute("href", "/projects/cta/instances");
    await expectNoAxeViolations(document.documentElement);
  });

  it("is read only on an instance, for every issue, staff or not (JSW-126)", async () => {
    setUp(true, { ...ISSUE, read_only: "instance 121 on pc1 is a copy to look at and QA, and never writes to the real world" });
    renderApp(URL);
    expect(await screen.findByTestId("issue-review-copy-hint")).toHaveTextContent("edit and approve the issue from the main app");
    expect(screen.queryByTestId("issue-review-staff-only")).not.toBeInTheDocument();
    expect(screen.queryByTestId("issue-review-summary-input")).not.toBeInTheDocument();
    expect(screen.queryByTestId("issue-review-approve")).not.toBeInTheDocument();
  });

  it("saves only what staff changed, with what the edit started from, and shows what Jira then holds", async () => {
    setUp(true);
    const user = userEvent.setup();
    renderApp(URL);
    const summary = await screen.findByTestId("issue-review-summary-input");
    const save = screen.getByRole("button", { name: "Save to Jira" });
    expect(save).toBeDisabled();
    expect(hasUnsavedWork()).toBe(false);

    await user.clear(summary);
    expect(screen.getByText("The summary can't be empty.")).toBeInTheDocument();
    expect(save).toBeDisabled();
    await user.type(summary, "Blunder and mistake filter");
    expect(save).toBeEnabled();
    expect(hasUnsavedWork()).toBe(true);

    const saved = { ...ISSUE, summary: "Blunder and mistake filter" };
    vi.mocked(reviewApi.saveIssueReview).mockResolvedValue(saved);
    await user.click(save);
    expect(reviewApi.saveIssueReview).toHaveBeenCalledWith("cta", "CTA-300", {
      summary: "Blunder and mistake filter",
      base: { summary: "Blunder filter", description: ISSUE.description },
    });
    expect(await screen.findByTestId("issue-review-saved")).toHaveTextContent("Saved to Jira");
    expect(screen.getByTestId("issue-review-summary")).toHaveTextContent("Blunder and mistake filter");
    expect(screen.getByTestId("issue-review-summary-input")).toHaveValue("Blunder and mistake filter");
    expect(screen.getByRole("button", { name: "Save to Jira" })).toBeDisabled();
    expect(hasUnsavedWork()).toBe(false);
  });

  it("edits the description as Markdown, previews it, and can discard it", async () => {
    setUp(true);
    const user = userEvent.setup();
    renderApp(URL);
    const description = await screen.findByTestId("issue-review-description-input");
    expect(description).toHaveValue(ISSUE.description);
    await user.type(description, "\n\n- one");
    await user.click(screen.getByRole("button", { name: "Show the preview" }));
    expect(within(screen.getByTestId("issue-review-preview")).getByRole("listitem")).toHaveTextContent("one");
    await user.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(description).toHaveValue(ISSUE.description);
    expect(screen.getByRole("button", { name: "Save to Jira" })).toBeDisabled();
  });

  it("refuses to overwrite what Jira changed meanwhile, and reloads it on request", async () => {
    setUp(true);
    const user = userEvent.setup();
    renderApp(URL);
    const description = await screen.findByTestId("issue-review-description-input");
    await user.type(description, " More.");
    vi.mocked(reviewApi.saveIssueReview).mockRejectedValue(new ApiError(409, "changed", {
      error: "CTA-300's description changed in Jira since this edit began: reload to see it", reason: "changed",
    }));
    await user.click(screen.getByRole("button", { name: "Save to Jira" }));
    const refused = await screen.findByTestId("issue-review-save-refused");
    expect(refused).toHaveTextContent("The issue changed in Jira since you opened it.");
    expect(refused).toHaveTextContent("CTA-300's description changed in Jira since this edit began");
    vi.mocked(reviewApi.getIssueReview).mockResolvedValue({ ...ISSUE, description: "Rewritten in Jira." });
    await user.click(within(refused).getByRole("button", { name: "Reload from Jira" }));
    await waitFor(() => expect(screen.getByTestId("issue-review-description-input")).toHaveValue("Rewritten in Jira."));
    expect(screen.queryByTestId("issue-review-save-refused")).not.toBeInTheDocument();
  });

  it("shows Jira's refusal with its reason", async () => {
    setUp(true);
    const user = userEvent.setup();
    renderApp(URL);
    await user.type(await screen.findByTestId("issue-review-summary-input"), "!");
    vi.mocked(reviewApi.saveIssueReview).mockRejectedValue(new ApiError(502, "auth", {
      error: "jira.sh issue edit as assigner: jira: HTTP 401 — unauthorized", reason: "auth",
    }));
    await user.click(screen.getByRole("button", { name: "Save to Jira" }));
    const refused = await screen.findByTestId("issue-review-save-refused");
    expect(refused).toHaveTextContent("Jira refused the project's credential");
    expect(refused).toHaveTextContent("HTTP 401 — unauthorized");
    expect(hasUnsavedWork()).toBe(true); // the edit is still there
  });

  it("approves the issue, and reads the approval back", async () => {
    setUp(true);
    const user = userEvent.setup();
    renderApp(URL);
    vi.mocked(reviewApi.approveIssue).mockResolvedValue({
      ...ISSUE, approval: { by: "s", at: "2026-11-26T19:05:00Z", author: "Assigner", comment_id: "9" },
    });
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(reviewApi.approveIssue).toHaveBeenCalledWith("cta", "CTA-300");
    expect(await screen.findByText(/Approved by s, /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("shows an approval by the lead conversation under the lead's name (JSW-55)", async () => {
    // The lead approves under away mode's box: `by` is its name, spaces included, never the Jira role's account.
    setUp(true, { ...ISSUE, approval: { by: "lead-3 for admin", at: "2026-11-26T19:05:00Z", author: "Assigner", comment_id: "9" } });
    renderApp(URL);
    expect(await screen.findByTestId("issue-review-approval")).toHaveTextContent("Approved by lead-3 for admin, ");
    expect(screen.getByTestId("issue-review-approval")).not.toHaveTextContent("Approved by Assigner");
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("says what the description keeps as Jira wrote it", async () => {
    setUp(true, { ...ISSUE, kept: ["table", "mention"], description: '```adf\n{"type": "table"}\n```' });
    renderApp(URL);
    expect(await screen.findByTestId("issue-review-kept")).toHaveTextContent("Markdown can't hold these (table, mention)");
  });

  it("says why an issue has no review here", async () => {
    setUp(false);
    vi.mocked(reviewApi.getIssueReview).mockRejectedValue(new ApiError(404, "nope", {
      error: "CTA-300 wasn't created by an assigner run of cta in this app", reason: "not_reviewable",
    }));
    renderApp(URL);
    const error = await screen.findByTestId("issue-review-error");
    expect(error).toHaveTextContent("CTA-300 could not be read.");
    expect(error).toHaveTextContent("Only an issue an assigner run created from this app has a review screen.");
    expect(error).toHaveTextContent("wasn't created by an assigner run of cta");
  });
});
