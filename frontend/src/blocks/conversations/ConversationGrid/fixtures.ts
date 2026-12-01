import type { ConversationTile } from "./ConversationGrid";

/** A review job's three conversations, as the job page maps them: the manager's plan step, two reviewers. */
export const TILES: ConversationTile[] = [
  {
    id: 101, name: "Plan step", role: "Manager", state: "done", stateLabel: "Done", figures: ["412,000 tokens", "$1.84", "6 min"],
    lines: [
      { id: "1", kind: "text", text: "Measuring the scope since 2026-11-01." },
      { id: "2", kind: "tool", text: "Bash: git log --since 2026-11-01 --shortstat" },
      { id: "3", kind: "result", text: "212 commits, 18,402 lines" },
      { id: "4", kind: "text", text: "Proposed 3 areas: backend, frontend, plugin." },
    ],
  },
  {
    id: 102, name: "Backend", role: "Reviewer", state: "running", stateLabel: "Running", figures: ["88,000 tokens", "$0.31"],
    lines: [
      { id: "1", kind: "text", text: "Reading core/jobs.py first." },
      { id: "2", kind: "tool", text: "Read: core/jobs.py" },
      { id: "3", kind: "tool", text: "Grep: select_for_update" },
    ],
  },
  {
    id: 103, name: "ממשק המשתמש", role: "Reviewer", state: "waiting", stateLabel: "Waiting for you", figures: [],
    note: "Paused: the 5-hour window, resumes at 18:00", lines: [],
  },
];

/** A reviewer that waits on the user: a permission it asked for, its first line, and its cards' region's id. */
export const WAITING_TILE: ConversationTile = {
  id: 104, name: "Frontend", role: "Reviewer", state: "waiting", stateLabel: "Waiting for you", figures: ["41,000 tokens", "$0.12"],
  lines: [
    { id: "1", kind: "text", text: "Running the frontend's tests." },
    { id: "2", kind: "tool", text: "Bash: yarn test:run" },
  ],
  attention: { label: "Waits on an ask", line: "Bash: Run the frontend's tests" },
  cardsId: "frontend-asks",
};
