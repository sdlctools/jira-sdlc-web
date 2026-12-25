import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import type { RunAsk } from "../../api/setup";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { ASK_DEFAULTS } from "../../test/runs";
import { Decided } from "./AskCards";

const ask = (over: Partial<RunAsk>): RunAsk => ({
  id: 3, kind: "question", status: "answered", tool_use_id: "t", tool_name: "AskUserQuestion", input: {}, reply: "", note: "",
  questions: [{ id: "q1", header: "Tab colour", question: "Which colour?", options: [], multi: false }], answers: [{ id: "q1", pick: ["Blue"], text: "" }],
  decided_by: "human:s", decided_at: null, created: "2026-12-24T08:00:00Z", expires_at: "2026-12-24T09:00:00Z", ...ASK_DEFAULTS, ...over,
} as unknown as RunAsk);

it("keeps an answered card's lines on the page's side, only their words in their own direction (backlog 417)", async () => {
  await i18n.changeLanguage("he");
  render(<AppThemeWithLang><ul><Decided ask={ask({})} testId="q" /><Decided ask={ask({ kind: "permission", status: "allowed", tool_name: "Bash" })} testId="p" /></ul></AppThemeWithLang>);
  const items = screen.getAllByRole("listitem");
  expect(items).toHaveLength(3);
  for (const item of items) expect(item).not.toHaveAttribute("dir");  // its bullet is the page's, inside the card
  expect(screen.getByText("Tab colour:").closest("bdi")).toHaveTextContent("Tab colour: Blue");
});
