/**
 * QA (JSW-51, `backend/server/core/qa_views.py`): this station's QA setting (Settings → QA), and a QA run's evidence,
 * its `qa/` folder (the report, screenshots, the GIF, console and network logs). Reading needs no session; the
 * setting's write a staff one. The project's and an issue's QA mode are a grant (`grants.ts`, `QA_SCOPE`).
 */
import { API_BASE_URL, ApiError, apiRequest, serverMessage } from "./client";
import type { QaEvidence, QaSetting } from "./types";

export const getQaSetting = () => apiRequest<QaSetting>("/qa-setting/");

/** Set what is given (staff): on or off, and the profile (its id; null: none, `default_model`). 400/403 say why not. */
export const setQaSetting = (fields: { enabled?: boolean; profile?: number | null }) =>
  apiRequest<QaSetting>("/qa-setting/", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(fields) });

/** A QA run's evidence; 404 for a run that isn't a QA run. */
export const getQaEvidence = (runId: number) => apiRequest<QaEvidence>(`/runs/${runId}/qa/`);

/** One evidence file's address (an `<img src>`): its name may hold subfolders, each segment encoded. */
export const qaFileUrl = (runId: number, name: string) =>
  `${API_BASE_URL}/api/v1/runs/${runId}/qa/files/${name.split("/").map(encodeURIComponent).join("/")}`;

/** One text file of it (a console or network log), as text. */
export async function getQaText(runId: number, name: string): Promise<string> {
  let response: Response;
  try {
    response = await globalThis.fetch(qaFileUrl(runId, name), { credentials: "same-origin" });
  } catch (cause) {
    throw new ApiError(0, cause instanceof Error ? cause.message : String(cause));
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new ApiError(response.status, serverMessage(body, `${response.status} ${response.statusText}`.trim()), body);
  }
  return response.text();
}
