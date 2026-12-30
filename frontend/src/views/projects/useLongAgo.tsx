import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { SetupRun } from "../../api/setup";
import { ConfirmDialog } from "../../design-system/components/dialogs";

/**
 * **One question before a run from long ago goes on** (JSW-177): when it ended, and that its issue is Done or its request had
 * failed, as the server says it (`SetupRun.ended_long_ago`). Returns how to press, and the dialog: a press on a run that ended
 * within the last day goes straight on. A question whose run somebody else went on with meanwhile is over: it doesn't open again
 * when that one stops. What the app resumes by itself never comes here.
 */
export function useLongAgo(run: SetupRun, testId: string): [press: (go: () => void) => void, dialog: ReactNode] {
  const { t, i18n } = useTranslation();
  const [held, setHeld] = useState<{ go: () => void } | null>(null);
  const old = run.ended_long_ago ?? null;
  const press = (go: () => void) => {
    if (old === null) go();
    else setHeld({ go });
  };
  if (old === null) {
    if (held !== null) setHeld(null);
    return [press, null];
  }
  const said = [
    t("setup.runs.goOn.longAgo.ended", {
      when: new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(old.ended)),
      ago: t("setup.runs.goOn.longAgo.ago", { count: old.days }),  // Intl's Hebrew says "(1)" and "(2)" after one and two days
    }),
    ...(old.issue_done !== "" ? [t("setup.runs.goOn.longAgo.issueDone", { key: old.issue_done })] : []),
    ...(old.request_failed !== null ? [t("setup.runs.goOn.longAgo.requestFailed", { id: old.request_failed })] : []),
  ];
  return [press, (
    <ConfirmDialog
      open={held !== null}
      onClose={() => setHeld(null)}
      onConfirm={() => {
        setHeld(null);
        held?.go();
      }}
      title={t("setup.runs.goOn.longAgo.title")}
      message={said.join(" ")}
      confirmLabel={t("setup.runs.goOn.longAgo.button")}
      cancelLabel={t("register.cancel")}
      testId={`${testId}-long-ago`}
    />
  )];
}
