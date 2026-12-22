import type { WorkerProfile } from "../../api/profiles";

/** A profile as a choice: its name, then what it runs (`opus-high · claude-opus-5-5, high`); only what it runs when it
 * has no name (a run whose profile is gone, or that was given a model with none). */
export const profileLabel = (p: Pick<WorkerProfile, "name" | "model" | "effort">) =>
  `${p.name === "" ? "" : `${p.name} · `}${p.model}${p.effort !== "" ? `, ${p.effort}` : ""}`;
