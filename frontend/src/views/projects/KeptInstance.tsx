import type { ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { Instance } from "../../api/types";
import { KeyValueList } from "../../design-system/components/lists";
import { LastOp } from "./InstanceStack";
import type { When } from "./instanceState";

/** What a kept row's record reads (the Instances tab's, or the issue view's: no `behind` there). */
export type KeptRecord = Pick<
  Instance,
  "id" | "worktree_path" | "branch" | "issue_key" | "n" | "state" | "home" | "retired_at" | "retired_by" | "ops" | "last_op"
>;

type Props = {
  slug: string;
  instance: KeptRecord;
  when: When;
  /** Link to the issue's own view (the Instances tab; the issue view is that view). */
  issueLink?: boolean;
  /** Its runs and its landing, read only (the Instances tab's panels), between the facts and the ops. */
  children?: ReactNode;
  testId: string;
};

/**
 * **A wiped or gone instance's record** (JSW-26): what happened to it (wiped by whom and when, or found gone), its N,
 * branch, worktree and home, what the wipe left, and every op it had with its log (a wipe's outlives the home; a start's,
 * stop's or teardown's went with it, and says so). Read only: the server refuses every action on it, so none is offered.
 */
export default function KeptInstance({ slug, instance, when, issueLink = false, children, testId }: Props) {
  const { t } = useTranslation();
  const ops = instance.ops ?? (instance.last_op !== null ? [instance.last_op] : []);
  const wipe = ops.find((op) => op.action === "wipe" && op.status === "done");
  const at = instance.retired_at !== null ? when(instance.retired_at) : "—";
  const line =
    instance.state === "gone"
      ? t("instances.kept.goneLine", { when: at })
      : instance.retired_by !== ""
        ? t("instances.kept.wipedLine", { when: at, by: instance.retired_by })
        : t("instances.kept.wipedLineNoBy", { when: at });

  return (
    <Stack sx={{ gap: 1.5 }} data-testid={testId}>
      <Typography variant="body2" data-testid={`${testId}-explain`}>{t(`instances.explain.${instance.state}`, { n: instance.n ?? "?" })}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-retired`}>
        <span dir="auto">{line}</span>
      </Typography>
      {issueLink && instance.issue_key !== "" && (
        <Box>
          <RouterLink to={`/issues/${instance.issue_key}`} data-testid={`${testId}-issue-link`}>{t("instances.kept.issueLink")}</RouterLink>
        </Box>
      )}
      <KeyValueList
        rows={[
          { id: "n", label: t("instances.kept.fields.n"), value: instance.n === null ? "—" : String(instance.n), dir: "ltr" },
          { id: "branch", label: t("instances.fields.branch"), value: instance.branch || "—", dir: "ltr" },
          { id: "worktree", label: t("instances.fields.worktree"), value: instance.worktree_path, dir: "ltr" },
          { id: "home", label: t("instances.fields.home"), value: instance.home || "—", dir: "ltr" },
          { id: "retired", label: t("instances.kept.fields.retired"), value: at, dir: "ltr" },
        ]}
        testId={`${testId}-facts`}
      />
      {wipe !== undefined && (
        <Box data-testid={`${testId}-left`}>
          <Typography variant="subtitle2" component="h4">{t("instances.kept.left")}</Typography>
          {wipe.left.length === 0 ? (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-left-nothing`}>{t("instances.kept.leftNothing")}</Typography>
          ) : (
            <Box component="ul" sx={{ my: 0.5, paddingInlineStart: 3 }}>
              {wipe.left.map((item) => <li key={item}><span dir="auto">{item}</span></li>)}
            </Box>
          )}
        </Box>
      )}
      {children}
      <Box data-testid={`${testId}-ops`}>
        <Typography variant="subtitle2" component="h4">{t("instances.kept.ops")}</Typography>
        {ops.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("instances.kept.opsNone")}</Typography>
        ) : (
          <Stack sx={{ gap: 1, mt: 0.5 }}>
            {ops.map((op) => <LastOp key={op.id} slug={slug} instanceId={instance.id} op={op} when={when} testId={`${testId}-op-${op.id}`} />)}
          </Stack>
        )}
      </Box>
    </Stack>
  );
}
