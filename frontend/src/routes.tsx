import type { RouteObject } from "react-router";

import { DefaultLayout } from "./views/main/Layout";
import NotFoundMain from "./views/main/NotFoundMain";
import SettingsMain from "./views/settings/SettingsMain";
import AboutMain from "./views/about/AboutMain";
import OverviewMain from "./views/overview/OverviewMain";
import IssuesMain from "./views/issues/IssuesMain";
import IssueMain from "./views/issues/IssueMain";
import StoryMain from "./views/stories/StoryMain";
import EpicMain from "./views/epics/EpicMain";
import ActiveMain from "./views/issues/ActiveMain";
import WaitingMain from "./views/ideas/WaitingMain";
import ProjectsMain from "./views/projects/ProjectsMain";
import ResourcesMain from "./views/resources/ResourcesMain";
import ProjectMain from "./views/projects/ProjectMain";
import ConversationMain from "./views/projects/ConversationMain";
import JobMain from "./views/jobs/JobMain";
import JobsMain from "./views/jobs/JobsMain";
import PlaygroundMain from "./views/projects/PlaygroundMain";
import PlaygroundPanelMain from "./views/projects/PlaygroundPanelMain";
import IssueReviewMain from "./views/projects/IssueReviewMain";
import AllowMain from "./views/auth/AllowMain";
import LoginMain from "./views/auth/LoginMain";

/**
 * **The Development section's routes** — dev-only (`yarn dev`), and this
 * array is the whole of the gate: the design gallery, every component of the
 * design system (`docs/design/README.md`). One splat route, so moving between
 * its pages keeps the gallery (and its switches) mounted.
 *
 * Each screen is loaded on demand through the route's own `lazy`, not a
 * static import: with `import.meta.env.DEV` replaced by `false` in a
 * production build there is no reference left, so no chunk is emitted.
 */
const devRoutes: RouteObject[] = import.meta.env.DEV
  ? [
      {
        path: "/dev/design/*",
        lazy: async () => ({ Component: (await import("./views/dev/design/DesignMain")).default }),
        // Arriving at the address itself, nothing to show for the frame the screen takes to load.
        hydrateFallbackElement: <></>,
        // A wide screen with a navigation of its own: it opens with the sidebar narrowed to its rail.
        handle: { title: "pages.designSystem", sidebar: "collapsed" },
      },
    ]
  : [];

/**
 * **The app's routes** — the shell and every screen behind it. Each screen's
 * route names it in its `handle` (`title`, a `pages.*` catalog key): the
 * shell makes the page title, the `main` landmark's name and the page's `h1`
 * of it (`views/main/routeHandle.ts`). `App.tsx` builds the browser router
 * over this; a test can build a memory router over the same table.
 *
 * A screen in the sidebar is also an entry in `views/main/navItems.ts`.
 */
export const appRoutes: RouteObject[] = [
  {
    path: "/",
    element: <DefaultLayout />,
    children: [
      { index: true, element: <OverviewMain />, handle: { title: "pages.overview" } },
      // The issues in flight, across every project (JSW-23).
      { path: "/active", element: <ActiveMain />, handle: { title: "pages.active" } },
      // The open questions on ideas, across every project, answerable in place (JSW-53).
      { path: "/waiting", element: <WaitingMain />, handle: { title: "pages.waiting" } },
      { path: "/issues", element: <IssuesMain />, handle: { title: "pages.issues" } },
      // Every project's jobs and the job kinds (JSW-63); its tab is a segment, the first when absent.
      { path: "/jobs", element: <JobsMain />, handle: { title: "pages.jobs" } },
      { path: "/jobs/:tab", element: <JobsMain />, handle: { title: "pages.jobs" } },
      // An issue's own view (JSW-23); its tab is a segment, the first when absent.
      { path: "/issues/:key", element: <IssueMain />, handle: { title: "pages.issue" } },
      { path: "/issues/:key/:tab", element: <IssueMain />, handle: { title: "pages.issue" } },
      // JSW-73: a story's page (its features as a graph, its order edited there, its landing).
      { path: "/stories/:key", element: <StoryMain />, handle: { title: "pages.story" } },
      // JSW-76: an epic's page (the whole topic, done and left).
      { path: "/epics/:key", element: <EpicMain />, handle: { title: "pages.epic" } },
      { path: "/projects", element: <ProjectsMain />, handle: { title: "pages.projects" } },
      { path: "/resources", element: <ResourcesMain />, handle: { title: "pages.resources" } },
      // A project's own page; its tab is a segment (`/projects/:slug/:tab`), the first when absent.
      { path: "/projects/:slug", element: <ProjectMain />, handle: { title: "pages.project" } },
      { path: "/projects/:slug/:tab", element: <ProjectMain />, handle: { title: "pages.project" } },
      // The Setup tab's own sections (JSW-49): `/projects/:slug/setup` and an unknown section land on the first.
      { path: "/projects/:slug/setup/:section", element: <ProjectMain />, handle: { title: "pages.project" } },
      // A synced conversation, read (onboarding slice 4c).
      { path: "/projects/:slug/conversations/:id", element: <ConversationMain />, handle: { title: "pages.conversation" } },
      // A project's job (JSW-62): its plan card, its conversation grid, its report.
      { path: "/projects/:slug/jobs/:jobId", element: <JobMain />, handle: { title: "pages.job" } },
      // A playground's page (JSW-122): its stack and its changes per repo.
      { path: "/projects/:slug/playgrounds/:instanceId", element: <PlaygroundMain />, handle: { title: "pages.playground" } },
      // An issue an assigner run created, reviewed: read, edited, approved (JSW-17).
      { path: "/projects/:slug/issues/:key", element: <IssueReviewMain />, handle: { title: "pages.issueReview" } },
      // A paused merge conflict resolved by hand, on the three-way merge screen (JSW-34). Its own chunk, loaded on
      // demand: only this screen carries its editor.
      {
        path: "/projects/:slug/instances/:instanceId/merge",
        lazy: async () => ({ Component: (await import("./views/projects/MergeScreenMain")).default }),
        hydrateFallbackElement: <></>,
        // Four panes side by side: it opens with the sidebar narrowed to its rail.
        handle: { title: "pages.mergeScreen", sidebar: "collapsed" },
      },
      { path: "/about", element: <AboutMain />, handle: { title: "pages.about" } },
      // Sign in (`?next=` the page to return to): every write needs a staff session.
      { path: "/login", element: <LoginMain />, handle: { title: "pages.login" } },
      // A session's request to sign in, allowed or denied by the user (`jsw login --request` prints this link).
      { path: "/allow/:id", element: <AllowMain />, handle: { title: "pages.allow" } },
      // Settings: one tab per segment. `/settings` and an unknown tab land on the first.
      { path: "/settings", element: <SettingsMain />, handle: { title: "pages.settings" } },
      { path: "/settings/:tab", element: <SettingsMain />, handle: { title: "pages.settings" } },
      // The Development section — dev-only; see `devRoutes` above.
      ...devRoutes,
      { path: "*", element: <NotFoundMain />, handle: { title: "pages.notFound" } },
    ],
  },
  // A playground's chat alone, with no shell: the Chrome extension's side panel frames it (frontend/extension/).
  { path: "/projects/:slug/playgrounds/:instanceId/chat", element: <PlaygroundPanelMain />, handle: { title: "pages.playgroundChat" } },
];
