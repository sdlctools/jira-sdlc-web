import { useTranslation } from "react-i18next";
import Typography from "@mui/material/Typography";

import type { BacklogEvent } from "../../api/backlog";
import { StatusTimeline, type StatusTimelineState } from "../../design-system/components/lists";

const FAILED = new Set(["rejected", "failed", "discarded"]);
const RUNNING = new Set(["planning", "in_request"]);

/** What an event's payload adds to its line: a reason, the item it merged into, the keys, the fields changed. */
function detailOf(payload: Record<string, unknown>, t: (key: string, values?: Record<string, unknown>) => string): string {
  const parts: string[] = [];
  if (typeof payload.reason === "string" && payload.reason !== "") parts.push(payload.reason);
  if (typeof payload.why === "string" && payload.why !== "") parts.push(payload.why);
  if (typeof payload.error === "string" && payload.error !== "") parts.push(payload.error);
  if (typeof payload.into === "number") parts.push(t("backlog.history.into", { id: payload.into }));
  if (typeof payload.request === "number") parts.push(t("backlog.requestId", { id: payload.request }));
  if (typeof payload.run === "number") parts.push(t("backlog.runId", { id: payload.run }));
  if (Array.isArray(payload.keys)) parts.push(payload.keys.join(", "));
  if (Array.isArray(payload.fields)) parts.push(t("backlog.history.fields", { fields: payload.fields.join(", ") }));
  return parts.join(" · ");
}

/** **An item's or a request's history** (JSW-35): its events, oldest first, each with its actor and when. */
export default function BacklogHistory({ events, testId }: { events: BacklogEvent[]; testId: string }) {
  const { t, i18n } = useTranslation();
  if (events.length === 0) return <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={testId}>{t("backlog.history.none")}</Typography>;
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  return (
    <StatusTimeline
      items={events.map((event) => {
        const what = event.type.split(".").pop() ?? event.type;
        const state: StatusTimelineState = FAILED.has(what) ? "failed" : RUNNING.has(what) ? "running" : "done";
        const by = typeof event.payload.by === "string" ? event.payload.by : "";
        const detail = detailOf(event.payload, t);
        return {
          id: String(event.id),
          state,
          label: t(`backlog.history.events.${what}`, { defaultValue: what }),
          detail: (
            <>
              <span dir="ltr">{when(event.created)}</span>
              {by !== "" && <> · <span dir="auto">{t("backlog.history.by", { who: by })}</span></>}
              {detail !== "" && <> · <span dir="auto">{detail}</span></>}
            </>
          ),
        };
      })}
      stateLabels={{ done: t("backlog.history.state.done"), running: t("backlog.history.state.running"), failed: t("backlog.history.state.failed"),
        warning: t("backlog.history.state.done"), waiting: t("backlog.history.state.running") }}
      ariaLabel={t("backlog.tabs.history")}
      testId={testId}
    />
  );
}
