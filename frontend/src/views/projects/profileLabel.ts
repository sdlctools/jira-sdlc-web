import type { WorkerProfile } from "../../api/profiles";

/** A profile as a choice: its name, then what it runs (`opus-high · claude-opus-5-5, high`). */
export const profileLabel = (p: Pick<WorkerProfile, "name" | "model" | "effort">) =>
  `${p.name} · ${p.model}${p.effort !== "" ? `, ${p.effort}` : ""}`;
