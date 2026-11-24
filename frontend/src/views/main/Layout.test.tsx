import { describe, expect, it } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import i18n from "../../i18n";
import { expectNoAxeViolations, PAGE_STRUCTURE_RULES } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { stubNarrowViewport } from "../../test/viewport";

describe("the shell", () => {
  it("renders the header, the sidebar, one main and the footer", () => {
    renderApp("/issues");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getByRole("contentinfo")).toHaveTextContent(/^v\d+\.\d+\.\d+$/);
    expect(screen.getByRole("link", { name: "jira-sdlc web" })).toHaveAttribute("href", "/");
  });

  it("titles the page from the route, and names main by it", async () => {
    renderApp("/projects");
    await waitFor(() => expect(document.title).toBe("Projects — jira-sdlc web"));
    expect(screen.getByRole("main", { name: "Projects" })).toBeInTheDocument();
  });

  it("adds the record a screen reports: a Settings tab", async () => {
    renderApp("/settings/appearance");
    await waitFor(() => expect(document.title).toBe("Appearance — Settings — jira-sdlc web"));
  });

  it("has exactly one h1: the screen's own when it renders one", () => {
    renderApp("/issues");
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]).toHaveTextContent("Issues");
    expect(screen.queryByTestId("layout-page-heading")).toBeNull();
  });

  it("titles the page in Hebrew under Hebrew", async () => {
    await i18n.changeLanguage("he");
    renderApp("/about");
    await waitFor(() => expect(document.title).toBe("אודות — jira-sdlc web"));
  });

  it("answers an unknown address with the not-found page, inside the shell", async () => {
    renderApp("/no/such/page");
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe("Page not found — jira-sdlc web"));
  });

  it("moves the focus to the new page's heading after a navigation", async () => {
    const user = userEvent.setup();
    renderApp("/issues");
    await user.click(screen.getByRole("link", { name: "About" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "About" })).toHaveFocus());
  });

  it("sends the skip link's focus to main", async () => {
    const user = userEvent.setup();
    renderApp("/issues");
    await user.click(screen.getByRole("link", { name: "Skip to main content" }));
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("toggles the colour scheme from the header", async () => {
    const user = userEvent.setup();
    renderApp("/");
    const toggle = await screen.findByRole("button", { name: "Toggle light and dark mode" });
    await user.click(toggle);
    await waitFor(() => expect(document.documentElement).toHaveAttribute("data-mui-color-scheme", "dark"));
    await user.click(toggle);
    await waitFor(() => expect(document.documentElement).toHaveAttribute("data-mui-color-scheme", "light"));
  });

  it("has a page's structure and no WCAG A / AA violations", async () => {
    renderApp("/projects");
    await expectNoAxeViolations(document.documentElement, { enable: PAGE_STRUCTURE_RULES });
  });
});

describe("under the breakpoint", () => {
  it("puts the sidebar in a drawer the header opens, and closes it on a navigation", async () => {
    stubNarrowViewport();
    const user = userEvent.setup();
    const { router } = renderApp("/issues");
    expect(screen.queryByRole("navigation", { name: "Main navigation" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    const drawer = await screen.findByRole("dialog", { name: "Main navigation" });
    await user.click(within(drawer).getByRole("link", { name: "About" }));

    expect(router.state.location.pathname).toBe("/about");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Main navigation" })).toBeNull());
  });

  it("keeps the brand name as the home link's accessible name", () => {
    stubNarrowViewport();
    renderApp("/");
    expect(screen.getByRole("link", { name: "jira-sdlc web" })).toBeInTheDocument();
  });
});

describe("the overview", () => {
  it("is reached from the not-found page", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/nope");
    await act(() => user.click(screen.getByRole("link", { name: "Go to the overview" })));
    expect(router.state.location.pathname).toBe("/");
  });
});
