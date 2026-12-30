import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ArrowDownwardRoundedIcon from "@mui/icons-material/ArrowDownwardRounded";
import ArrowUpwardRoundedIcon from "@mui/icons-material/ArrowUpwardRounded";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";

import {
  discardBacklogRequest, editBacklogRequest, getBacklogRequest, planBacklogRequest, setBacklogRequestTeam, stopBacklogRequest,
  type BacklogItem, type BacklogRequestDetail, type ItemBrief,
} from "../../api/backlog";
import { refusalText } from "../../api/client";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { IconAction } from "../../design-system/components/toolbars";
import { MarkdownText } from "../../design-system/patterns/content";
import { InspectorPanel } from "../../design-system/patterns/panels";
import { useInstance } from "../auth/AuthProvider";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import RequestTeam from "../shared/RequestTeam";
import SignInHint from "../shared/SignInHint";
import EpicField from "../shared/EpicField";
import { REQUEST_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import AssignerPanel from "./AssignerPanel";
import BacklogHistory from "./BacklogHistory";
import { PlannedIssues } from "./BacklogItemPanel";
import { REQUEST_STATE } from "./backlogFormat";
import { ChangeTeamDialog, PlanRequestDialog } from "./RequestTeamDialogs";

type Props = {
  slug: string;
  id: number;
  /** The list's items: the triaged ones can be added to a draft. */
  items: BacklogItem[];
  staff: boolean;
  onChanged: () => void;
  onOpenItem: (id: number) => void;
  onClose: () => void;
  testId?: string;
};

type Draft = { title: string; text: string; items: ItemBrief[] };

const draftOf = (req: BacklogRequestDetail): Draft => ({ title: req.title, text: req.text, items: req.items });
const sameItems = (a: ItemBrief[], b: ItemBrief[]) => a.length === b.length && a.every((item, i) => item.id === b[i].id);

/**
 * **A backlog request's panel** (JSW-35): a draft's title, text (prefilled from its items, within the assigner's
 * limit) and items in their order, saved, discarded or planned (Plan it picks the station and the team, JSW-61); then
 * its team (changeable while planning or planned) and the assigner run it queued, followed as the Instances tab follows
 * one (its questions too: a question in prose waits for the Reply under it), and once it ends the issues it created, or
 * why it failed.
 */
export default function BacklogRequestPanel({ slug, id, items, staff, onChanged, onOpenItem, onClose, testId = "backlog-request" }: Props) {
  const { t } = useTranslation();
  const instance = useInstance();
  const [version, setVersion] = useState(0);
  const [shown, setShown] = useState<BacklogRequestDetail | null>(null);
  const loaded = useLoad(() => getBacklogRequest(slug, id), `backlog-request:${slug}:${id}:${version}`);
  const req = loaded.data ?? (shown?.id === id ? shown : undefined);
  const [draft, setDraft] = useState<{ id: number; updated: string; value: Draft } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<"discard" | "stop" | "stopLimit" | null>(null);
  // Plan it's dialog (where and with which team, JSW-61), and a planned request's team change.
  const [dialog, setDialog] = useState<"plan" | "team" | null>(null);

  // Kept across a re-read (the poll's, a save's), so the panel doesn't blink while it loads.
  if (loaded.data !== undefined && loaded.data !== shown) setShown(loaded.data);
  // A draft is edited from what the server last said; a newer read (after a save) starts the edit again.
  const value = req !== undefined && draft !== null && draft.id === req.id && draft.updated === req.updated ? draft.value : req !== undefined ? draftOf(req) : null;
  const dirty = req !== undefined && value !== null && req.status === "draft"
    && (value.title !== req.title || value.text !== req.text || !sameItems(value.items, req.items));
  useUnsavedWorkGuard(dirty);
  const planning = req?.status === "planning";
  // Its own events and its project's runs' say when to read it again (JSW-42); a poll only while the stream is down.
  useEventRefresh(
    (event) => event.project_slug === slug
      && ((event.subject_type === "BacklogRequest" && event.subject_id === id)
        || (planning && (event.type.startsWith("run.") || event.type.startsWith("ask.")))),
    () => setVersion((v) => v + 1),
    { active: planning, fallbackMs: REQUEST_POLL_MS },
  );

  if (req === undefined || value === null) {
    return loaded.error !== undefined
      ? <InlineAlert severity="error" testId={`${testId}-error`}>{t("backlog.error")}</InlineAlert>
      : <LoadingLine testId={`${testId}-loading`}>{t("backlog.loading")}</LoadingLine>;
  }
  const edit = (next: Partial<Draft>) => setDraft({ id: req.id, updated: req.updated, value: { ...value, ...next } });
  const act = (call: () => Promise<BacklogRequestDetail>) => {
    setBusy(true);
    setError(null);
    return call().then(
      (next) => {
        setShown(next);
        setDraft(null);
        setVersion((v) => v + 1);
        onChanged();
      },
      (cause: unknown) => setError(refusalText(cause)),
    ).finally(() => setBusy(false));
  };
  const save = () => {
    const fields: Partial<{ title: string; text: string; items: number[] }> = {};
    if (value.title !== req.title) fields.title = value.title.trim();
    if (value.text !== req.text) fields.text = value.text;
    if (!sameItems(value.items, req.items)) fields.items = value.items.map((item) => item.id);
    void act(() => editBacklogRequest(slug, req.id, fields));
  };
  const move = (from: number, to: number) => {
    const next = [...value.items];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    edit({ items: next });
  };
  const isDraft = req.status === "draft";
  const tooLong = value.text.length > req.text_max;
  const off = !staff || busy;
  const addable = items.filter((item) => item.status === "triaged" && !value.items.some((chosen) => chosen.id === item.id));
  const planBlocked = instance !== null ? t("instanceGuard.assigner") : dirty ? t("backlog.request.saveFirst")
    : tooLong ? t("backlog.request.tooLong", { max: req.text_max }) : value.items.length === 0 ? t("backlog.request.noItems") : "";

  const editor = (
    <Stack sx={{ gap: 2 }}>
      <TextInputField label={t("backlog.request.titleLabel")} value={value.title} onChange={(title) => edit({ title })} dir="auto" disabled={!staff} testId={`${testId}-title`} />
      <TextInputField
        label={t("backlog.request.text")}
        value={value.text}
        onChange={(text) => edit({ text })}
        multiline
        rows={12}
        dir="auto"
        error={tooLong}
        helperText={tooLong ? t("backlog.request.tooLong", { max: req.text_max }) : t("backlog.request.count", { n: value.text.length, max: req.text_max })}
        disabled={!staff}
        testId={`${testId}-text`}
      />
      <Box>
        <Typography variant="subtitle2" component="h3" sx={{ mb: 0.5 }}>{t("backlog.request.items")}</Typography>
        <Box component="ol" sx={{ m: 0, paddingInlineStart: 3 }} data-testid={`${testId}-items`}>
          {value.items.map((item, i) => (
            <Box component="li" key={item.id} data-testid={`${testId}-items-${item.id}`}>
              <Stack direction="row" sx={{ alignItems: "center", gap: 0.5 }}>
                <Link component="button" type="button" onClick={() => onOpenItem(item.id)} sx={{ textAlign: "start", flexGrow: 1 }}>
                  <span dir="auto">{item.title}</span>
                </Link>
                <IconAction label={t("backlog.request.up", { title: item.title })} onClick={() => move(i, i - 1)} disabled={!staff || i === 0} testId={`${testId}-up-${item.id}`}>
                  <ArrowUpwardRoundedIcon fontSize="small" />
                </IconAction>
                <IconAction label={t("backlog.request.down", { title: item.title })} onClick={() => move(i, i + 1)} disabled={!staff || i === value.items.length - 1} testId={`${testId}-down-${item.id}`}>
                  <ArrowDownwardRoundedIcon fontSize="small" />
                </IconAction>
                <IconAction label={t("backlog.request.remove", { title: item.title })} onClick={() => edit({ items: value.items.filter((other) => other.id !== item.id) })} disabled={!staff || value.items.length === 1} testId={`${testId}-remove-${item.id}`}>
                  <CloseRoundedIcon fontSize="small" />
                </IconAction>
              </Stack>
            </Box>
          ))}
        </Box>
        {staff && addable.length > 0 && (
          <Box sx={{ mt: 1, maxWidth: 360 }}>
            <SelectField
              label={t("backlog.request.add")}
              value=""
              onChange={(picked) => {
                const item = addable.find((other) => String(other.id) === picked);
                if (item !== undefined) edit({ items: [...value.items, { id: item.id, title: item.title, status: item.status }] });
              }}
              options={addable.map((item) => ({ value: String(item.id), label: `#${item.id} ${item.title}` }))}
              optionDir="auto"
              fullWidth
              testId={`${testId}-add`}
            />
          </Box>
        )}
      </Box>
      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
        <Button size="small" variant="outlined" onClick={save} disabled={off || !dirty || tooLong || value.title.trim() === ""} data-testid={`${testId}-save`}>{t("backlog.request.save")}</Button>
        <Button size="small" variant="outlined" color="error" onClick={() => setConfirm("discard")} disabled={off} data-testid={`${testId}-discard`}>{t("backlog.request.discard")}</Button>
        <Box component="span" title={planBlocked || undefined}>
          <Button size="small" variant="contained" onClick={() => setDialog("plan")} disabled={off || planBlocked !== ""} data-testid={`${testId}-plan`}>{t("backlog.request.plan")}</Button>
        </Box>
        {planBlocked !== "" && <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-plan-blocked`}>{planBlocked}</Typography>}
      </Stack>
    </Stack>
  );

  const way = req.run_detail?.go_on ?? null;
  const comesBack = req.status === "failed" && way !== null && way.how === "continue" && way.refused === "";
  // Who may plan may change a planning or planned request's team (JSW-61).
  const teamChangeable = staff && (req.status === "planning" || req.status === "planned");
  const ended = (
    <Stack sx={{ gap: 2 }}>
      <Box data-testid={`${testId}-team`}>
        <Typography variant="subtitle2" component="h3">{t("backlog.request.team.label")}</Typography>
        <RequestTeam team={req.team} changes={req.team_changes} testId={`${testId}-team-shown`} />
        {teamChangeable && (
          <Button size="small" variant="outlined" sx={{ mt: 1 }} onClick={() => setDialog("team")} disabled={busy} data-testid={`${testId}-team-change`}>
            {t("backlog.request.team.change")}
          </Button>
        )}
      </Box>
      {req.issues.length > 0 && <PlannedIssues issues={req.issues} testId={`${testId}-issues`} />}
      {req.status === "failed" && (
        <InlineAlert severity="error" title={t("backlog.request.failed")} testId={`${testId}-failed`}>
          <span dir="auto">{req.error}</span>
        </InlineAlert>
      )}
      {req.waiting_for_reply && (
        <InlineAlert severity="info" title={t("backlog.request.waitingTitle")} testId={`${testId}-waiting`}>
          {t("backlog.request.waiting")}
        </InlineAlert>
      )}
      {req.can_stop && !req.waiting_for_reply && (
        <InlineAlert severity="warning" title={t("backlog.request.limitTitle")} testId={`${testId}-limit`}>
          {t("backlog.request.limit")}
        </InlineAlert>
      )}
      {req.can_stop && (
        <Box>
          <Button size="small" variant="outlined" color="error" onClick={() => setConfirm(req.waiting_for_reply ? "stop" : "stopLimit")} disabled={off} data-testid={`${testId}-stop`}>
            {t(req.waiting_for_reply ? "backlog.request.stop" : "backlog.request.stopRequest")}
          </Button>
        </Box>
      )}
      {comesBack && <Typography variant="body2" data-testid={`${testId}-comes-back`}>{t("backlog.request.comesBack")}</Typography>}
      <Box>
        <Typography variant="subtitle2" component="h3">{t("backlog.request.items")}</Typography>
        <Box component="ol" sx={{ m: 0, paddingInlineStart: 3 }} data-testid={`${testId}-items`}>
          {req.items.map((item) => (
            <li key={item.id}>
              <Link component="button" type="button" onClick={() => onOpenItem(item.id)} sx={{ textAlign: "start" }}><span dir="auto">{item.title}</span></Link>
            </li>
          ))}
        </Box>
      </Box>
      <Box>
        <Typography variant="subtitle2" component="h3">{t("backlog.request.text")}</Typography>
        <Box sx={{ borderInlineStart: 3, borderColor: "divider", paddingInlineStart: 1.5 }}>
          <MarkdownText markdown={req.text} headingOffset={3} dense testId={`${testId}-text-shown`} />
        </Box>
      </Box>
      {req.run_detail !== null && (
        <AssignerPanel
          key={req.run_detail.id}
          slug={slug}
          initial={req.run_detail}
          staff={staff}
          startable={false}
          // A failed request comes back with the run that goes on (JSW-177); a planned one's work is its issues' now.
          readOnly={req.status !== "planning" && req.status !== "failed"}
          onChanged={() => setVersion((v) => v + 1)}
          testId={`${testId}-run`}
        />
      )}
    </Stack>
  );

  return (
    <>
      <InspectorPanel
        title={<span dir="auto">{req.title}</span>}
        subtitle={t("backlog.requestId", { id: req.id })}
        headerEnd={<StateBadge state={REQUEST_STATE[req.status]} label={t(`backlog.requestStatus.${req.status}`)} size="small" testId={`${testId}-status`} />}
        tabs={[
          {
            id: "details",
            label: t("backlog.tabs.details"),
            content: (
              <Stack sx={{ gap: 2 }}>
                {error !== null && (
                  <InlineAlert severity="error" title={t("backlog.refused")} testId={`${testId}-refused`}>
                    <span dir="auto">{error}</span>
                  </InlineAlert>
                )}
                <SignInHint text={t("backlog.signIn")} testId={`${testId}-sign-in-hint`} />
                <EpicField slug={slug} kind="request" id={req.id} epic={req.epic} staff={staff}
                  onChanged={() => { setVersion((v) => v + 1); onChanged(); }} testId={`${testId}-epic`} />
                {isDraft ? editor : ended}
              </Stack>
            ),
          },
          { id: "history", label: t("backlog.tabs.history"), content: <BacklogHistory events={req.history} testId={`${testId}-history`} /> },
        ]}
        onClose={onClose}
        closeLabel={t("backlog.close")}
        ariaLabel={t("backlog.requestPanel")}
        testId={testId}
      />
      <ConfirmDialog
        open={confirm !== null}
        onClose={() => setConfirm(null)}
        onConfirm={() => {
          const what = confirm;
          setConfirm(null);
          if (what === "discard") void act(() => discardBacklogRequest(slug, req.id));
          if (what === "stop" || what === "stopLimit") void act(() => stopBacklogRequest(slug, req.id));
        }}
        title={confirm === null ? "" : t(`backlog.request.confirm.${confirm}.title`)}
        message={confirm === null ? "" : t(`backlog.request.confirm.${confirm}.message`)}
        confirmLabel={confirm === null ? "" : t(`backlog.request.confirm.${confirm}.button`)}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-confirm`}
      />
      {dialog === "plan" && (
        <PlanRequestDialog
          onClose={() => setDialog(null)}
          onPlan={(team) => {
            setDialog(null);
            void act(() => planBacklogRequest(slug, req.id, { team }));
          }}
          testId={`${testId}-plan-dialog`}
        />
      )}
      {dialog === "team" && (
        <ChangeTeamDialog
          current={req.team}
          onClose={() => setDialog(null)}
          onChange={(team) => {
            setDialog(null);
            void act(() => setBacklogRequestTeam(slug, req.id, team));
          }}
          testId={`${testId}-team-dialog`}
        />
      )}
    </>
  );
}
