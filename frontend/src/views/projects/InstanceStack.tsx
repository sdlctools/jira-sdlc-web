import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import DeleteForeverRoundedIcon from "@mui/icons-material/DeleteForeverRounded";
import DeleteOutlineRoundedIcon from "@mui/icons-material/DeleteOutlineRounded";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { refusalText } from "../../api/client";
import type { Instance, InstanceAction, InstanceConflict, InstanceOp, InstanceOpLog } from "../../api/types";
import { getInstanceChanges, getInstanceOpLog, requestInstanceOp } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { DisclosureRow, KeyValueList } from "../../design-system/components/lists";
import InstanceCopyHint from "../shared/InstanceCopyHint";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";
import { opLive, type When } from "./instanceState";
import { DiscardSummary } from "./PlaygroundChanges";

const ACTIONS: InstanceAction[] = ["start", "stop", "teardown", "wipe"];
const ACTION_ICON: Record<InstanceAction, ReactNode> = {
  start: <PlayArrowRoundedIcon />,
  stop: <StopRoundedIcon />,
  teardown: <DeleteOutlineRoundedIcon />,
  wipe: <DeleteForeverRoundedIcon />,
};
/** The actions that can't be undone, confirmed first. */
const DESTRUCTIVE = new Set<InstanceAction>(["teardown", "wipe"]);

/** What the stack's part of an instance reads: an Instances tab row's, or the issue view's (JSW-23). */
export type StackInstance = Omit<Instance, "behind" | "landing_refusal" | "last_run" | "last_review" | "last_landing">;

type Props = {
  slug: string;
  instance: StackInstance;
  staff: boolean;
  when: When;
  onChanged: () => void;
  /** Shown under the explanation (the Instances tab's review line). */
  afterExplain?: ReactNode;
  /** Shown before `./stack status`'s report (the Instances tab's run and merge panels). */
  beforeReport?: ReactNode;
  /** A side panel's (a playground's Stack tab): its URLs as buttons first, a short list of where it lives, and
   * `./stack status` with the rest behind a disclosure. */
  compact?: boolean;
  testId: string;
};

/**
 * **An instance's stack** (onboarding slices 5a, 5b; JSW-14): what its state means, start, stop, tear down and wipe
 * (the last two confirmed first, the wipe listing what goes), its latest op and that op's log, its conflicts, its URLs
 * and where it lives, and `./stack status`'s report. The body of an Instances tab row, and the issue view's Stack tab
 * (JSW-23). Why an action can't be asked for now is the server's (`refusals`), said on the disabled button.
 */
export default function InstanceStack({ slug, instance, staff, when, onChanged, afterExplain, beforeReport, compact = false, testId }: Props) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState<InstanceAction | null>(null);
  const [confirming, setConfirming] = useState<InstanceAction | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const urls = Object.entries(instance.urls);
  const op = instance.last_op;
  const running = opLive(op);
  // A playground's wipe is its Discard (JSW-122): its own confirm, which shows what goes, and asks with confirm: true.
  const playground = instance.kind === "playground";

  const ask = async (action: InstanceAction) => {
    setAsking(action);
    setRefused(null);
    try {
      await (playground && action === "wipe" ? requestInstanceOp(slug, instance.id, action, true) : requestInstanceOp(slug, instance.id, action));
      onChanged();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setAsking(null);
      setConfirming(null);
    }
  };

  return (
    <>
      <Stack sx={{ gap: 1.5 }}>
        {compact && <UrlButtons urls={urls} testId={`${testId}-urls`} />}
        <Typography variant="body2" sx={compact ? { color: "text.secondary" } : undefined} data-testid={`${testId}-explain`}>{instance.n === null && instance.state === "absent" ? t("instances.explain.noInstance") : t(`instances.explain.${instance.state}`, { n: instance.n })}</Typography>
        {afterExplain}
        {/* Without staff they show disabled, the hint under them saying why (JSW-25). */}
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }} data-testid={`${testId}-actions`}>
          {ACTIONS.map((action) => {
            const why = instance.refusals[action];
            return (
              <Box component="span" key={action} title={why || undefined}>
                <Button
                  variant={action === "start" ? "contained" : "outlined"}
                  color={DESTRUCTIVE.has(action) ? "error" : "primary"}
                  startIcon={ACTION_ICON[action]}
                  disabled={!staff || why !== "" || running || asking !== null}
                  onClick={() => (DESTRUCTIVE.has(action) ? setConfirming(action) : void ask(action))}
                  data-testid={`${testId}-${action}`}
                >
                  {playground && action === "wipe" ? t("playgrounds.discard") : t(`instances.op.do.${action}`)}
                </Button>
              </Box>
            );
          })}
        </Stack>
        <SignInHint text={t("auth.hint.stack")} testId={`${testId}-sign-in-hint`} />
        <InstanceCopyHint reason={instance.read_only} testId={`${testId}-copy-hint`} />
        {refused !== null && (
          <InlineAlert severity="error" title={t("instances.op.refused")} testId={`${testId}-op-refused`}>
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
        {op !== null && <LastOp key={op.id} slug={slug} instanceId={instance.id} op={op} when={when} testId={`${testId}-op`} />}
        {instance.conflicts.map((c) => (
          <InlineAlert key={c.kind} severity="warning" testId={`${testId}-conflict-${c.kind}-detail`}>
            <span dir="auto">{conflictText(t, instance, c)}</span>
          </InlineAlert>
        ))}
        {compact ? (
          <>
            <KeyValueList
              rows={[
                ...(instance.n === null ? [] : [{ id: "n", label: t("instances.fields.instance"), value: String(instance.n), dir: "ltr" as const }]),
                { id: "branch", label: t("instances.fields.branch"), value: instance.branch || "—", dir: "ltr" },
                { id: "worktree", label: t("instances.fields.worktree"), value: instance.worktree_path, dir: "ltr" },
              ]}
              testId={`${testId}-facts`}
            />
            {beforeReport}
            <DisclosureRow
              title={instance.status_text === "" ? t("instances.compact.details") : instance.status_exit === null ? t("instances.reportNoExit") : t("instances.report", { code: instance.status_exit })}
              testId={`${testId}-details`}
            >
              <KeyValueList
                rows={[
                  { id: "home", label: t("instances.fields.home"), value: instance.home || "—", dir: "ltr" },
                  { id: "owner", label: t("instances.fields.owner"), value: instance.owner || t("instances.noOwner"), dir: "ltr" },
                  { id: "checked", label: t("instances.fields.checked"), value: when(instance.checked_at), dir: "ltr" },
                ]}
                testId={`${testId}-details-facts`}
              />
              {instance.status_text !== "" && <MachineText testId={`${testId}-report`}>{instance.status_text}</MachineText>}
            </DisclosureRow>
          </>
        ) : (<>
        <KeyValueList
          rows={[
            {
              id: "urls",
              label: t("instances.fields.urls"),
              value: urls.length === 0 ? t("instances.noUrls") : (
                <Stack component="span" sx={{ gap: 0.5 }}>
                  {urls.map(([label, url]) => (
                    <span key={label}>{label}: <a href={url} target="_blank" rel="noreferrer">{url}</a></span>
                  ))}
                </Stack>
              ),
              dir: "ltr",
            },
            { id: "worktree", label: t("instances.fields.worktree"), value: instance.worktree_path, dir: "ltr" },
            { id: "branch", label: t("instances.fields.branch"), value: instance.branch || "—", dir: "ltr" },
            { id: "home", label: t("instances.fields.home"), value: instance.home || "—", dir: "ltr" },
            { id: "owner", label: t("instances.fields.owner"), value: instance.owner || t("instances.noOwner"), dir: "ltr" },
            { id: "checked", label: t("instances.fields.checked"), value: when(instance.checked_at), dir: "ltr" },
          ]}
          testId={`${testId}-facts`}
        />
        {beforeReport}
        {instance.status_text !== "" && (
          <Box>
            <Typography variant="subtitle2" component="h4">
              {instance.status_exit === null ? t("instances.reportNoExit") : t("instances.report", { code: instance.status_exit })}
            </Typography>
            <MachineText testId={`${testId}-report`}>{instance.status_text}</MachineText>
          </Box>
        )}
        </>)}
      </Stack>
      <ConfirmDialog
        open={confirming === "teardown"}
        onClose={() => setConfirming(null)}
        onConfirm={() => void ask("teardown")}
        title={t("instances.op.confirmTitle", { n: instance.n, key: instance.issue_key })}
        message={t("instances.op.confirmMessage", { n: instance.n })}
        confirmLabel={t("instances.op.do.teardown")}
        cancelLabel={t("instances.op.cancel")}
        tone="destructive"
        busy={asking === "teardown"}
        testId={`${testId}-confirm`}
      />
      {playground && confirming === "wipe" && (
        <DiscardDialog
          slug={slug}
          instance={instance}
          busy={asking === "wipe"}
          onClose={() => setConfirming(null)}
          onConfirm={() => void ask("wipe")}
          testId={`${testId}-discard-confirm`}
        />
      )}
      <ConfirmDialog
        open={confirming === "wipe" && !playground}
        onClose={() => setConfirming(null)}
        onConfirm={() => void ask("wipe")}
        title={t("instances.op.wipeTitle", { n: instance.n ?? "?", key: instance.issue_key || instance.worktree_path })}
        message={t("instances.op.wipeMessage")}
        confirmLabel={t("instances.op.do.wipe")}
        cancelLabel={t("instances.op.cancel")}
        tone="destructive"
        busy={asking === "wipe"}
        testId={`${testId}-wipe-confirm`}
      >
        <Box component="ul" sx={{ my: 1, paddingInlineStart: 3 }} data-testid={`${testId}-wipe-list`}>
          {instance.n !== null && <li><span dir="ltr">{`./stack teardown --instance ${instance.n}`}</span>{t("instances.op.wipeTeardown")}</li>}
          <li>{t("instances.op.wipeWorktree")} <span dir="ltr">{instance.worktree_path}</span></li>
          {instance.branch !== "" && <li>{t("instances.op.wipeBranch")} <span dir="ltr">{instance.branch}</span></li>}
          {instance.home !== "" && <li>{t("instances.op.wipeHome")} <span dir="ltr">{instance.home}</span></li>}
        </Box>
        {instance.issue !== null && !instance.issue.done && (
          <InlineAlert severity="warning" testId={`${testId}-wipe-not-done`}>
            {instance.issue.status === ""
              ? t("instances.op.wipeNotSeen", { key: instance.issue_key })
              : t("instances.op.wipeNotDone", { key: instance.issue_key, status: instance.issue.status })}
          </InlineAlert>
        )}
      </ConfirmDialog>
    </>
  );
}

/** The instance's services as link buttons, each named for its service (its URL on hover and in its name). */
function UrlButtons({ urls, testId }: { urls: [string, string][]; testId: string }) {
  const { t } = useTranslation();
  if (urls.length === 0) {
    return <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={testId}>{t("instances.fields.urls")}: {t("instances.noUrls")}</Typography>;
  }
  return (
    <Stack direction="row" component="ul" aria-label={t("instances.compact.urls")} sx={{ listStyle: "none", m: 0, p: 0, gap: 1, flexWrap: "wrap" }} data-testid={testId}>
      {urls.map(([label, url]) => (
        <li key={label}>
          <Button
            size="small"
            variant="outlined"
            href={url}
            target="_blank"
            rel="noreferrer"
            endIcon={<OpenInNewRoundedIcon />}
            title={url}
            aria-label={t("instances.compact.openUrl", { name: label, url })}
            data-testid={`${testId}-${label.replace(/\W+/g, "-")}`}
          >
            <span dir="auto">{label}</span>
          </Button>
        </li>
      ))}
    </Stack>
  );
}

/** A playground's Discard confirm (JSW-122): what it changed per repo, read when it opens, and what goes with it. */
function DiscardDialog({ slug, instance, busy, onClose, onConfirm, testId }: {
  slug: string; instance: StackInstance; busy: boolean; onClose: () => void; onConfirm: () => void; testId: string;
}) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getInstanceChanges(slug, instance.id), `discard:${slug}:${instance.id}`);
  const name = instance.playground?.name ?? instance.branch;
  return (
    <ConfirmDialog
      open
      onClose={onClose}
      onConfirm={onConfirm}
      title={t("playgrounds.discardTitle", { name })}
      message={t("playgrounds.discardMessage")}
      confirmLabel={t("playgrounds.discard")}
      cancelLabel={t("instances.op.cancel")}
      tone="destructive"
      busy={busy}
      confirmDisabled={loaded.loading}
      width="sm"
      testId={testId}
    >
      <DiscardSummary data={loaded.data} error={loaded.error !== undefined} testId={`${testId}-summary`} />
    </ConfirmDialog>
  );
}

/** An op of the instance (its latest, or one of a kept row's record): what was asked, how it went, its log on request. */
export function LastOp({ slug, instanceId, op, when, testId }: { slug: string; instanceId: number; op: InstanceOp; when: When; testId: string }) {
  const { t } = useTranslation();
  const [log, setLog] = useState<InstanceOpLog | null>(null);
  const [logFailed, setLogFailed] = useState(false);
  const live = opLive(op);
  const action = t(`instances.op.name.${op.action}`);
  const line = live
    ? t(`instances.op.status.${op.status}`, { action, by: op.requested_by })
    : t(`instances.op.status.${op.status}`, { action, when: when(op.finished ?? op.created) });
  const showLog = async () => {
    setLogFailed(false);
    try {
      setLog(await getInstanceOpLog(slug, instanceId, op.id));
    } catch {
      setLogFailed(true);
    }
  };
  return (
    <Box data-testid={testId}>
      {op.status === "failed" ? (
        <InlineAlert severity="error" title={line} testId={`${testId}-failed`}>
          <span dir="auto">{op.error}</span>
        </InlineAlert>
      ) : (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-line`}>{line}</Typography>
      )}
      {op.has_log && !live && (
        <Button size="small" sx={{ mt: 0.5 }} onClick={() => void showLog()} data-testid={`${testId}-show-log`}>
          {log === null ? t("instances.op.showLog") : t("instances.op.reloadLog")}
        </Button>
      )}
      {logFailed && <InlineAlert severity="error" testId={`${testId}-log-error`}>{t("instances.op.logError")}</InlineAlert>}
      {log !== null && (
        <Box sx={{ mt: 0.5 }}>
          {log.truncated && <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("instances.op.logTruncated")}</Typography>}
          <MachineText testId={`${testId}-log`}>{log.removed ? t("instances.op.logRemoved") : (log.error ?? (log.text || t("instances.op.logEmpty")))}</MachineText>
        </Box>
      )}
    </Box>
  );
}

export function MachineText({ children, testId }: { children: string; testId: string }) {
  return (
    <Box
      component="pre"
      dir="ltr"
      data-testid={testId}
      sx={{ m: 0, mt: 0.5, fontFamily: "monospace", fontSize: "caption.fontSize", whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 360, overflowY: "auto" }}
    >
      {children}
    </Box>
  );
}

function conflictText(t: ReturnType<typeof useTranslation>["t"], instance: StackInstance, c: InstanceConflict) {
  return t("instances.conflictDetail.held", { n: instance.n, owner: c.with });
}
