/**
 * UI chrome — the app shell's brand, navigation labels, page names, the
 * screens' words and the accessible names of controls. `he.ts` is typed
 * against this object, so a key added here and forgotten there is a compile
 * error.
 */
const en = {
  app: {
    brandText: "jira-sdlc web",
  },
  nav: {
    ariaLabel: "Main navigation",
    toggleColorMode: "Toggle light and dark mode",
    switchLanguage: "Switch language",
    /**
     * The language switch's question while a screen holds unsaved work: the
     * language is in the address, so switching makes the router anew and the
     * screen remounts.
     */
    switchLanguageConfirm: {
      title: "Switch language?",
      message: "Switching language reloads the screen — unsaved changes will be lost.",
      confirm: "Switch",
      cancel: "Stay",
    },
    folders: {
      workspace: "Workspace",
      development: "Development",
      about: "About",
    },
    overview: "Overview",
    issues: "Issues",
    projects: "Projects",
    designSystem: "Design system",
    about: "About",
    settingsAppearance: "Appearance",
  },
  shell: {
    skipToMain: "Skip to main content",
    openNav: "Open navigation",
    collapseNav: "Collapse navigation",
    settings: "Settings",
    expandNav: "Expand navigation",
  },
  /** Each language's name in this catalog's language — the language switch's list. */
  language: {
    en: "English",
    he: "Hebrew",
  },
  /** Every screen's name — its route's `handle.title`: the page title, the `main` landmark's name and its `h1`. */
  pages: {
    overview: "Overview",
    issues: "Issues",
    projects: "Projects",
    project: "Project",
    designSystem: "Design system",
    about: "About",
    settings: "Settings",
    notFound: "Page not found",
  },
  placeholder: {
    notBuilt: "This screen is not built yet.",
  },
  notFound: {
    message: "There is no page at this address.",
    home: "Go to the overview",
  },
  overview: {
    eyebrow: "Workspace",
    projectsChip: "{{count}} projects",
    intro: "Every project managed with the jira-sdlc plugin, read together: commits, Jira issues and the assistant sessions that produced them. Nothing here is estimated: each figure is a count, or a sum of numbers measured from the sessions.",
    tiles: {
      commits: "Commits",
      issues: "Jira issues",
      conversations: "Conversations",
      tokens: "Total tokens",
    },
    notCollected: "Not collected",
    noEarlier: "No earlier data",
    sparkline: "{{label}} per day, {{from}} to {{to}}",
    window: "Last 30 days: {{from}} to {{to}}",
    tokensTitle: "Tokens per day, by project",
    tokensSubtitle: "Measured tokens (input, output, cache reads and writes), stacked by project",
    commitsTitle: "Commits per day, by project",
    commitsSubtitle: "Dashed lines are releases",
    latestIssues: "Latest issues",
    latestIssuesSubtitle: "{{count}} issues across every project, newest first",
    allIssues: "All issues",
    hideDone: "Hide done",
    issuesByProject: "Issues by project",
    issuesByStatus: "Issues by status",
    error: "The overview could not be loaded.",
    loading: "Loading the overview…",
    empty: "No projects yet. Import the GitHub Web Viewer's history or register a project.",
  },
  issues: {
    intro: "Every project's Jira issues, newest first.",
    project: "Project",
    allProjects: "All projects",
    search: "Search issues",
    clearSearch: "Clear the search",
    hideDone: "Hide done",
    count: "{{shown}} of {{total}} issues",
    columns: {
      key: "Key",
      project: "Project",
      summary: "Summary",
      type: "Type",
      status: "Status",
      created: "Created",
      updated: "Updated",
    },
    empty: "No issues.",
    noMatch: "No issue matches.",
    loading: "Loading issues…",
    error: "The issues could not be loaded.",
    rowsPerPage: "Rows per page",
    displayed: "{{from}}–{{to}} of {{count}}",
  },
  projects: {
    intro: "The repositories managed with the jira-sdlc plugin on this machine.",
    columns: {
      key: "Key",
      name: "Name",
      base: "Base branch",
      commits: "Commits",
      issues: "Issues",
      conversations: "Conversations",
      worktrees: "Worktrees",
      path: "Path",
    },
    empty: "No projects yet.",
    loading: "Loading projects…",
    error: "The projects could not be loaded.",
  },
  project: {
    tabs: {
      info: "Info",
      commits: "Commits",
      issues: "Jira",
      conversations: "Conversations",
      worktrees: "Worktrees",
    },
    tabsLabel: "The project's views",
    stats: {
      commits: "Commits",
      issues: "Issues",
      conversations: "Conversations",
      branches: "Branches",
      worktrees: "Worktrees",
    },
    git: "Git",
    jira: "Jira",
    fields: {
      path: "Main checkout",
      remote: "Remote",
      base: "Base branch",
      production: "Production branch",
      current: "Checked out",
      tip: "Head",
      jiraKey: "Project key",
      jiraSite: "Site",
      statuses: "Workflow",
      imported: "Imported",
      synced: "Last git sync",
      jiraSynced: "Last Jira sync",
      conversationsSynced: "Last conversations sync",
    },
    never: "Never",
    commits: {
      columns: { sha: "Commit", date: "Date", author: "Author", subject: "Subject", refs: "Refs" },
      empty: "No commits.",
    },
    conversations: {
      columns: {
        started: "Started",
        skill: "Skill",
        issue: "Issue",
        provider: "Assistant",
        turns: "Turns",
        tokens: "Tokens",
        tools: "Tool calls",
        duration: "Duration",
        where: "Where",
      },
      empty: "No conversations.",
      notCollected: "This project's sessions are not collected.",
    },
    worktrees: {
      columns: { path: "Path", branch: "Branch", head: "Head", flags: "Flags" },
      locked: "locked",
      prunable: "prunable",
      empty: "No worktrees.",
    },
    notFound: "There is no project “{{slug}}”.",
    error: "The project could not be loaded.",
    loading: "Loading the project…",
  },
  /** Jira's statuses as the badge reads them: the status itself is data, shown as written. */
  common: {
    notMeasured: "–",
    loadMore: "Show more",
    sortHint: "Sort by a column from its header.",
  },
  about: {
    intro: "The local control plane for projects managed with the jira-sdlc plugin. Built with Django, Dagster, React, MUI and ControlFreak's design system.",
    features: {
      title: "What is included",
      shell: "A header, a sidebar of folders that follows the route, and a drawer on narrow windows",
      languages: "English and Hebrew, with the language in the address and right-to-left mirroring",
      themes: "Three themes, each light and dark, checked for WCAG AA contrast",
      accessibility: "A skip link, page titles and headings, focus on navigation, and axe checks in the tests",
      tests: "Vitest with Testing Library: unit tests and rendered UI tests",
    },
  },
  settings: {
    appearance: {
      intro: "Choose how the app looks. A theme restyles every screen at once and is remembered on this device.",
      theme: "Theme",
      /** Each registered theme's name — its `labelKey` (`design-system/themes/`). */
      themes: {
        default: "Default",
        "high-contrast": "High contrast",
        console: "Console",
      },
      modeNote: "Every theme has a light and a dark version; the switch in the header moves between them.",
      colorMode: "Color mode",
      light: "Light",
      dark: "Dark",
      system: "System",
      language: "Language",
    },
  },
};

export default en;
