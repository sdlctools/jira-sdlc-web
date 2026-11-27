import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, Link as RouterLink, RouterProvider } from "react-router";

import { expectNoAxeViolations } from "../../../../test/axe";
import MarkdownText from "./MarkdownText";
import { isSafeHref } from "./markdownComponents";

vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    parse: vi.fn(async () => ({ diagramType: "flowchart-v2" })),
    render: vi.fn(async () => ({ svg: "<svg data-drawn=\"yes\"></svg>" })),
  },
}));

const DIAGRAM_LABELS = { diagram: "Diagram", source: "Show the source", error: "Can't draw it" };

const rendered = async (testId = "md") => {
  await waitFor(() => expect(screen.getByTestId(testId)).toHaveAttribute("data-state", "rendered"));
  return screen.getByTestId(testId);
};

describe("MarkdownText", () => {
  it("draws headings one level down, lists, tables, task lists and code", async () => {
    const text = "# Goal\n\nSome **bold** text.\n\n## Scope\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- [x] done\n\n```\nyarn test\n```\n\nRun `cf status`.";
    render(<MarkdownText markdown={text} taskLabels={{ done: "Done:", open: "To do:" }} testId="md" />);
    const root = await rendered();
    expect(within(root).getByRole("heading", { level: 2, name: "Goal" })).toBeInTheDocument();
    expect(within(root).getByRole("heading", { level: 3, name: "Scope" })).toBeInTheDocument();
    expect(within(root).getByText("bold").tagName).toBe("STRONG");
    expect(within(root).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
    expect(within(root).getByRole("table")).toHaveTextContent("12");
    expect(root.querySelector("[data-checked=true]")).toHaveTextContent("Done:");
    expect(within(root).queryByRole("checkbox")).toBeNull();
    expect(within(root).getByText("yarn test").closest("pre")).toHaveAttribute("dir", "ltr");
    expect(within(root).getByText("cf status").tagName).toBe("CODE");
    await expectNoAxeViolations(root);
  });

  it("runs nothing from the text: JSX, expressions, imports and raw HTML stay text or are dropped", async () => {
    const text = 'import x from "./x.js"\n\nexport const y = 1\n\nA {1 + 1} sum.\n\n<script>window.PWNED = 1</script>\n\n<b>raw</b> html\n\n<Custom />';
    render(<MarkdownText markdown={text} testId="md" />);
    const root = await rendered();
    expect(root).toHaveTextContent('import x from "./x.js"');
    expect(root).toHaveTextContent("A {1 + 1} sum.");
    expect(root.querySelector("script")).toBeNull();
    expect(root.querySelector("b")).toBeNull();
    expect((window as unknown as { PWNED?: number }).PWNED).toBeUndefined();
  });

  it("with htmlAsText, raw HTML is shown as its text: a tag-like word stays, nothing becomes an element", async () => {
    const text = "Approved by <user>, <when>.\n\n<script>window.PWNED = 1</script>\n\n- <b>raw</b> in a list\n\n> a <KEY> quoted";
    render(<MarkdownText markdown={text} htmlAsText testId="md" />);
    const root = await rendered();
    expect(root).toHaveTextContent("Approved by <user>, <when>.");
    expect(root).toHaveTextContent("<script>window.PWNED = 1</script>");
    expect(within(root).getByRole("listitem")).toHaveTextContent("<b>raw</b> in a list");
    expect(root.querySelector("blockquote")).toHaveTextContent("a <KEY> quoted");
    expect(root.querySelector("script")).toBeNull();
    expect(root.querySelector("b")).toBeNull();
    expect((window as unknown as { PWNED?: number }).PWNED).toBeUndefined();
    await expectNoAxeViolations(root);
  });

  it("links in-app addresses through the given link, the web as new tabs, and drops unsafe schemes", async () => {
    const text = "[plan](/plans/3) · [web](https://example.com) · [bad](javascript:alert(1))";
    const router = createMemoryRouter([{ path: "*", element: <MarkdownText markdown={text} internalLink={RouterLink} testId="md" /> }]);
    render(<RouterProvider router={router} />);
    const root = await rendered();
    expect(within(root).getByRole("link", { name: "plan" })).toHaveAttribute("href", "/plans/3");
    expect(within(root).getByRole("link", { name: "web" })).toHaveAttribute("target", "_blank");
    expect(within(root).queryByRole("link", { name: "bad" })).toBeNull();
    expect(root).toHaveTextContent("bad");
  });

  it("draws a fenced mermaid block when given the diagram's words", async () => {
    const text = "## Diagram\n\n```mermaid\nflowchart LR\n  a --> b\n```\n\n```bash\nyarn test\n```";
    render(<MarkdownText markdown={text} diagramLabels={DIAGRAM_LABELS} testId="md" />);
    const root = await rendered();
    await waitFor(() => expect(within(root).getByTestId("md-diagram")).toHaveAttribute("data-state", "rendered"));
    expect(within(root).getByRole("img", { name: "Diagram" }).querySelector("svg")).toHaveAttribute("data-drawn", "yes");
    // Any other code block stays code.
    expect(within(root).getByText("yarn test").closest("pre")).toHaveAttribute("dir", "ltr");
  });

  it("without the diagram's words, a mermaid block stays code", async () => {
    render(<MarkdownText markdown={"```mermaid\nflowchart LR\n  a --> b\n```"} testId="md" />);
    const root = await rendered();
    expect(within(root).queryByTestId("md-diagram")).toBeNull();
    expect(within(root).getByText(/a --> b/).closest("pre")).toBeInTheDocument();
  });

  it("draws at once, and a dense one sets its text as body2 (a transcript's messages)", () => {
    render(<MarkdownText markdown={"# Title\n\nSome *words*."} dense testId="md" />);
    const root = screen.getByTestId("md");
    expect(root).toHaveAttribute("data-state", "rendered");
    expect(within(root).getByRole("heading", { level: 2, name: "Title" })).toBeInTheDocument();
    expect(within(root).getByText("words").tagName).toBe("EM");
  });
});

describe("isSafeHref", () => {
  it.each(["/plans/3", "#top", "./a.md", "../b", "https://x.org", "http://x.org", "mailto:a@b.c", "guides/one"])("allows %s", (href) => {
    expect(isSafeHref(href)).toBe(true);
  });
  it.each(["javascript:alert(1)", " JavaScript:x", "data:text/html,x", "vbscript:x", "//evil.example"])("refuses %s", (href) => {
    expect(isSafeHref(href)).toBe(false);
  });
});
