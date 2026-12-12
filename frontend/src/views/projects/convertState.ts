import type { SetupRun } from "../../api/setup";

/** What a convert run (JSW-123) that ended without converting says: its marker's reason (`NOT CONVERTED: …`), its
 * error (it failed or was stopped), or that it ended with no marker at all; null while it runs, or once converted. */
export function notConvertedWhy(run: SetupRun): "reason" | "error" | "noMarker" | null {
  if (run.outcome === "converted" || run.status === "queued" || run.status === "running") return null;
  if (run.outcome === "not_converted") return "reason";
  if (run.status === "failed" || run.status === "cancelled") return "error";
  return "noMarker";
}
