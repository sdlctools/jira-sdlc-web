import type { IdeaDetail, IdeaStatus, QuestionStatus } from "../../api/ideas";
import type { StateBadgeState } from "../../design-system/components/feedback";

/** How an idea's status reads as a badge's colour. */
export const IDEA_STATE: Record<IdeaStatus, StateBadgeState> = {
  seed: "idle", exploring: "running", shaped: "waiting", promoted: "done", parked: "cancelled", dropped: "failed",
};

export const QUESTION_STATE: Record<QuestionStatus, StateBadgeState> = { open: "waiting", answered: "done", withdrawn: "cancelled" };

/** An idea's place in its project's Ideas tab. */
export const ideaPath = (slug: string, id: number) => `/projects/${encodeURIComponent(slug)}/ideas?idea=${id}`;

/** What an idea's first promoted item says: the user's words, then the design. */
export const whatOf = (idea: Pick<IdeaDetail, "words" | "body">) => [idea.words.trim(), idea.body.trim()].filter((p) => p !== "").join("\n\n");
