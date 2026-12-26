import { useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import {
  editBacklogItem, getBacklogItem, mergeBacklogItem, rejectBacklogItem, reopenBacklogItem, triageBacklogItem,
  type BacklogItem, type BacklogItemDetail, type BacklogTag, type PlannedIssue,
} from "../../api/backlog";
import { refusalText } from "../../api/client";
import { IssueStatusChip } from "../../blocks/status";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { InspectorPanel } from "../../design-system/patterns/panels";
import SignInHint from "../shared/SignInHint";
import EpicField from "../shared/EpicField";
import { useLoad } from "../shared/useLoad";
import BacklogHistory from "./BacklogHistory";
import BacklogItemDialog from "./BacklogItemDialog";
import ItemTags from "./ItemTags";
import { ITEM_STATE } from "./backlogFormat";

type Props = {
  slug: string;
  id: number;
  /** The list's items: what this one can be merged into. */
  items: BacklogItem[];
  /** The project's list of tags. */
  tags: BacklogTag[];
  /** The list's reads so far: a change made on the item's row reads it again here. */
  listVersion: number;
  staff: boolean;
  /** The signed-in user's name ("" signed out): they edit the new items they added. */
  /** A change was saved: the list reads again. */
  onChanged: () => void;
  onOpenItem: (id: number) => void;
  onOpenRequest: (id: number) => void;
  onManageTags: () => void;
  onClose: () => void;
  testId?: string;
};

/** The issues an item or a request was planned as, each linking to its issue view with its Jira status now. */
export function PlannedIssues({ issues, testId }: { issues: PlannedIssue[]; testId: string }) {
  const { t } = useTranslation();
  return (
    <Stack component="ul" sx={{ m: 0, p: 0, listStyle: "none", gap: 0.5 }} data-testid={testId}>
      {issues.map((issue) => (
        <Stack component="li" key={issue.key} direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap" }}>
          <Typography variant="body2">
            {t("backlog.plannedAs")}{" "}
            <Link component={RouterLink} to={`/issues/${issue.key}`} data-testid={`${testId}-${issue.key}`}>
              <span dir="ltr">{issue.key}</span>
            </Link>
          </Typography>
          {issue.known ? <IssueStatusChip status={issue.status} testId={`${testId}-${issue.key}-status`} />
            : <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("backlog.notSynced")}</Typography>}
          {issue.summary !== "" && <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }}>{issue.summary}</Typography>}
          {issue.story === true && (
            <Link component={RouterLink} to={`/stories/${issue.key}`} data-testid={`${testId}-${issue.key}-story`}>
              {t("backlog.storyPage")}
            </Link>
          )}
        </Stack>
      ))}
    </Stack>
  );
}

/**
 * **A backlog item's panel** (JSW-35): its fields, what it was planned as (its issues' Jira status read now, never
 * stored on it), what merged into it and the requests that held it; its history (the events); and the triage actions,
 * staff's (a user edits the new items they added).
 */
export default function BacklogItemPanel({ slug, id, items, tags, listVersion, staff, onChanged, onOpenItem, onOpenRequest, onManageTags, onClose, testId = "backlog-item" }: Props) {
  const { t, i18n } = useTranslation();
  const [version, setVersion] = useState(0);
  const [shown, setShown] = useState<BacklogItemDetail | null>(null);
  const loaded = useLoad(() => getBacklogItem(slug, id), `backlog-item:${slug}:${id}:${version}:${listVersion}`);
  // Kept while it is read again, so the panel doesn't blink.
  if (loaded.data !== undefined && loaded.data !== shown) setShown(loaded.data);
  const item = loaded.data ?? (shown?.id === id ? shown : undefined);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"edit" | "merge" | "reject" | null>(null);
  const [into, setInto] = useState("");
  const [reason, setReason] = useState("");
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  const act = (call: () => Promise<BacklogItemDetail>) => {
    setBusy(true);
    setError(null);
    return call().then(
      (next) => {
        setShown(next);
        setVersion((v) => v + 1);
        onChanged();
      },
      (cause: unknown) => setError(refusalText(cause)),
    ).finally(() => setBusy(false));
  };

  if (item === undefined) {
    return loaded.error !== undefined
      ? <InlineAlert severity="error" testId={`${testId}-error`}>{t("backlog.error")}</InlineAlert>
      : <LoadingLine testId={`${testId}-loading`}>{t("backlog.loading")}</LoadingLine>;
  }
  const editable = item.status === "new" || item.status === "triaged";
  const current = item.request;
  // JSW-100: every write needs a right; a signed-in user who isn't staff edits nothing.
  const canEdit = editable && staff;
  const targets = items.filter((other) => other.id !== item.id && other.status !== "merged" && other.status !== "rejected");
  const button = (label: string, onClick: () => void, test: string, enabled = staff) => (
    <Button size="small" variant="outlined" onClick={onClick} disabled={!enabled || busy} data-testid={`${testId}-${test}`}>{label}</Button>
  );
  const itemLink = (other: { id: number; title: string }) => (
    <Link component="button" type="button" onClick={() => onOpenItem(other.id)} data-testid={`${testId}-item-${other.id}`} sx={{ textAlign: "start" }}>
      <span dir="auto">{other.title}</span>
    </Link>
  );
  const rows: { id: string; label: string; value: ReactNode; dir?: "ltr" | "auto" }[] = [
    { id: "urgency", label: t("backlog.fields.urgency"), value: t(`backlog.urgency.${item.urgency}`) },
    { id: "impact", label: t("backlog.fields.impact"), value: t(`backlog.impact.${item.impact}`) },
    { id: "source", label: t("backlog.fields.source"), value: t(`backlog.source.${item.source}`) },
    { id: "by", label: t("backlog.fields.by"), value: item.by, dir: "auto" },
    { id: "created", label: t("backlog.fields.created"), value: when(item.created), dir: "ltr" },
  ];
  if (item.run !== null) rows.push({ id: "run", label: t("backlog.fields.run"), value: t("backlog.runId", { id: item.run }), dir: "ltr" });
  if (item.refs.length > 0) rows.push({ id: "refs", label: t("backlog.fields.refs"), value: item.refs.join(", "), dir: "ltr" });

  const details = (
    <Stack sx={{ gap: 2 }}>
      {error !== null && (
        <InlineAlert severity="error" title={t("backlog.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }} data-testid={`${testId}-actions`}>
        {(canEdit || (editable && !staff)) && button(t("backlog.actions.edit"), () => setDialog("edit"), "edit", canEdit)}
        {item.status === "new" && button(t("backlog.actions.triage"), () => void act(() => triageBacklogItem(slug, item.id)), "triage")}
        {editable && button(t("backlog.actions.merge"), () => { setInto(""); setDialog("merge"); }, "merge")}
        {editable && button(t("backlog.actions.reject"), () => { setReason(""); setDialog("reject"); }, "reject")}
        {(item.status === "merged" || item.status === "rejected") && button(t("backlog.actions.reopen"), () => void act(() => reopenBacklogItem(slug, item.id)), "reopen")}
      </Stack>
      <SignInHint text={t("backlog.signIn")} testId={`${testId}-sign-in-hint`} />
      <Stack direction="row" sx={{ gap: 0.5, alignItems: "center", flexWrap: "wrap" }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("backlog.fields.tags")}</Typography>
        {item.tags.length === 0 && <Typography variant="body2">{t("backlog.tags.none")}</Typography>}
        <ItemTags slug={slug} item={item} tags={tags} staff={staff} removable onManage={onManageTags} testId={`${testId}-tags`}
          onChanged={(next) => { setShown(next); onChanged(); }} />
      </Stack>
      <EpicField slug={slug} kind="item" id={item.id} epic={item.epic} staff={staff}
        onChanged={() => { setVersion((v) => v + 1); onChanged(); }} testId={`${testId}-epic`} />
      {item.issues.length > 0 && <PlannedIssues issues={item.issues} testId={`${testId}-issues`} />}
      {item.status === "merged" && item.merged_into_item !== null && (
        <Typography variant="body2" data-testid={`${testId}-merged-into`}>{t("backlog.mergedInto")} {itemLink(item.merged_into_item)}</Typography>
      )}
      {item.status === "rejected" && (
        <InlineAlert severity="warning" title={t("backlog.rejectedTitle")} testId={`${testId}-rejected`}>
          <span dir="auto">{item.reject_reason}</span>
        </InlineAlert>
      )}
      {current !== null && item.status === "in_request" && (
        <Typography variant="body2" data-testid={`${testId}-in-request`}>
          {t("backlog.inRequest")}{" "}
          <Link component="button" type="button" onClick={() => onOpenRequest(current)}>{t("backlog.requestId", { id: current })}</Link>
        </Typography>
      )}
      <KeyValueList rows={rows} testId={`${testId}-fields`} />
      {item.what !== "" && (
        <Box>
          <Typography variant="subtitle2" component="h3">{t("backlog.fields.what")}</Typography>
          <MarkdownText markdown={item.what} headingOffset={3} dense testId={`${testId}-what`} />
        </Box>
      )}
      {item.why !== "" && (
        <Box>
          <Typography variant="subtitle2" component="h3">{t("backlog.fields.why")}</Typography>
          <MarkdownText markdown={item.why} headingOffset={3} dense testId={`${testId}-why`} />
        </Box>
      )}
      {item.merged_items.length > 0 && (
        <Box data-testid={`${testId}-merged-items`}>
          <Typography variant="subtitle2" component="h3">{t("backlog.mergedItems")}</Typography>
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
            {item.merged_items.map((other) => <li key={other.id}>{itemLink(other)}</li>)}
          </Box>
        </Box>
      )}
      {item.requests.length > 0 && (
        <Box data-testid={`${testId}-requests`}>
          <Typography variant="subtitle2" component="h3">{t("backlog.requests.title")}</Typography>
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
            {item.requests.map((r) => (
              <li key={r.id}>
                <Link component="button" type="button" onClick={() => onOpenRequest(r.id)}><span dir="auto">{r.title}</span></Link>
                {" · "}{t(`backlog.requestStatus.${r.status}`)}
              </li>
            ))}
          </Box>
        </Box>
      )}
    </Stack>
  );

  return (
    <>
      <InspectorPanel
        title={<span dir="auto">{item.title}</span>}
        subtitle={t("backlog.itemId", { id: item.id })}
        headerEnd={<StateBadge state={ITEM_STATE[item.status]} label={t(`backlog.status.${item.status}`)} size="small" testId={`${testId}-status`} />}
        tabs={[
          { id: "details", label: t("backlog.tabs.details"), content: details },
          { id: "history", label: t("backlog.tabs.history"), content: <BacklogHistory events={item.history} testId={`${testId}-history`} /> },
        ]}
        onClose={onClose}
        closeLabel={t("backlog.close")}
        ariaLabel={t("backlog.itemPanel")}
        testId={testId}
      />
      {dialog === "edit" && (
        <BacklogItemDialog
          key={item.updated}
          open
          item={item}
          tags={tags}
          onSave={(fields) => {
            setBusy(true);
            return editBacklogItem(slug, item.id, fields).then((next) => {
              setShown(next);
              setVersion((v) => v + 1);
              onChanged();
            }).finally(() => setBusy(false));
          }}
          onClose={() => setDialog(null)}
          testId={`${testId}-edit-dialog`}
        />
      )}
      <FormDialog
        open={dialog === "merge"}
        onClose={() => setDialog(null)}
        onSubmit={() => {
          setDialog(null);
          void act(() => mergeBacklogItem(slug, item.id, Number(into)));
        }}
        title={t("backlog.merge.title")}
        submitLabel={t("backlog.merge.submit")}
        cancelLabel={t("register.cancel")}
        submitDisabled={into === ""}
        testId={`${testId}-merge-dialog`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t("backlog.merge.intro")}</Typography>
        <SelectField
          label={t("backlog.merge.into")}
          value={into}
          onChange={setInto}
          options={targets.map((other) => ({ value: String(other.id), label: `#${other.id} ${other.title}` }))}
          optionDir="auto"
          fullWidth
          testId={`${testId}-merge-into`}
        />
      </FormDialog>
      <FormDialog
        open={dialog === "reject"}
        onClose={() => setDialog(null)}
        onSubmit={() => {
          setDialog(null);
          void act(() => rejectBacklogItem(slug, item.id, reason.trim()));
        }}
        title={t("backlog.reject.title")}
        submitLabel={t("backlog.reject.submit")}
        cancelLabel={t("register.cancel")}
        submitDisabled={reason.trim() === ""}
        testId={`${testId}-reject-dialog`}
      >
        <TextInputField label={t("backlog.reject.reason")} value={reason} onChange={setReason} multiline rows={3} dir="auto" testId={`${testId}-reject-reason`} />
      </FormDialog>
    </>
  );
}
