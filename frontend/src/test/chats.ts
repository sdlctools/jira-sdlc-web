import type { ChatSummary, ChatTurn, PlaygroundChat } from "../api/types";
import { RUN_DEFAULTS, served } from "./runs";

const AT = "2026-12-22T10:00:00Z";

/** A turn of a playground's chat (JSW-124), ended with its reply unless said otherwise. */
export const chatTurn = (over: Partial<ChatTurn>): ChatTurn => served({
  id: 60, chat: 60, kind: "playground", status: "done", requested_by: "s", note: "Move the tabs to the left.", created: AT,
  started: AT, finished: AT, session_id: "5e1d", exit_code: 0, outcome: "", marker: "", pr_url: "", cost_usd: 0.4,
  error: "", waiting: 0, revises: null, revisable: false, issue_key: "", checkout_path: "/w/worktree-playground-tab-layout",
  instance: 5, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS,
  message: "Move the tabs to the left.", reply: "Moved them; committed **abc123** on playground/tab-layout.", ...over,
});

/** A chat's line, as the server makes it of the chat's turns. */
export function chatSummary(turns: readonly ChatTurn[], over: Partial<ChatSummary> = {}): ChatSummary {
  const [first, latest] = [turns[0], turns[turns.length - 1]];
  const resumed = turns.filter((t) => t.session_id !== "").at(-1);
  return {
    id: first.chat, session_id: resumed?.session_id ?? null, resumable: resumed !== undefined, turns: turns.length,
    started: first.created, last: latest.finished ?? latest.created, first_message: first.message, files: first.files?.length ?? 0,
    cost_usd: latest.cost_usd, context: null, window: null, profile: latest.profile, model: latest.model, effort: latest.effort, subagents: latest.subagents ?? null,
    live: latest.status === "queued" || latest.status === "running" ? latest.id : null,
    state: latest.outcome === "limit_stopped" ? "limit" : latest.status !== "queued" && latest.status !== "running" ? "" : latest.waiting > 0 ? "waiting" : "working", ...over,
  };
}

/** What `GET playgrounds/5/chat/` answers for the chat of `turns` (one chat's), beside `others`' lines. */
export function playgroundChat(turns: ChatTurn[], over: Partial<PlaygroundChat> = {}, others: ChatSummary[] = []): PlaygroundChat {
  const chats = [...(turns.length > 0 ? [chatSummary(turns)] : []), ...others];
  return {
    playground: {
      id: 5, kind: "playground", name: "tab-layout", branch: "playground/tab-layout", issue_key: "", state: "running",
      urls: { "web app": "http://i31.localhost:2031/" }, worktree_path: "/w/worktree-playground-tab-layout",
      project: { slug: "cta", name: "Chess trainer" },
    },
    chat: turns[0]?.chat ?? null, session_id: chats[0]?.session_id ?? null, turns, count: turns.length, chats,
    default_profile: { profile: null, model: "opus", effort: "high" },
    live: chats.find((c) => c.live !== null)?.live ?? null, held_by: null, refusal: "", ...over,
  };
}
