import { useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { revokeAgentSession } from "../../api/agents";
import { refusalText } from "../../api/client";
import {
  createLeadConversation, getHandoverEstimate, getLeadDetail, getLeadRecap, getLeadView, queueHandoverRun, saveInstructions, setAway,
  type AwayBox, type Instructions, type LeadConversation, type LeadView,
} from "../../api/lead";
import { BaseDialog, ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { CheckboxField, CopyField, SettingsSection, SwitchField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

type PastColumn = "lead" | "started" | "ended" | "how" | "chain" | "instructions" | "handover" | "conversation";
type Predecessor = NonNullable<LeadView["predecessor"]>;
const LIVE_RUN = ["queued", "running"];

/** Machine text a reader may need whole (a brief, a recap): wrapped as written, scrolled past its height. */
const textBox = { m: 0, p: 1.5, whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontFamily: "monospace", fontSize: "caption.fontSize",
  bgcolor: "background.sunken", borderRadius: 1, maxHeight: 360, overflow: "auto" } as const;

/** An ISO time as a `datetime-local` field holds it (the browser's own zone), and back. */
const toField = (iso: string | null) => {
  if (iso === null) return "";
  const at = new Date(iso);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}T${two(at.getHours())}:${two(at.getMinutes())}`;
};
const fromField = (value: string) => (value === "" || Number.isNaN(new Date(value).getTime()) ? null : new Date(value).toISOString());

/**
 * **Settings → Lead** (`/settings/lead`, JSW-55): the one conversation the user plans with. "New lead conversation"
 * shows a one-time code and the line that starts it (the API's `command`: the app's plugin checkout and the standing instructions, then `"/jira-sdlc:lead <code>"`), once; binding it ends the
 * previous lead (the handover), and a code never used ends nothing. The live lead is shown with its conversation, and
 * **away mode**: a switch, a box per action the user may let the lead do while away, and an optional end after which
 * every box goes inert by itself. The past lead conversations are listed under it. Staff only.
 *
 * JSW-56: the **standing instructions** are a field here (each save a version); the line carries them inline, shown
 * wrapped and copied exact. A new lead starts with its predecessor's recap; when that one has no handover the view asks
 * first: make it from its conversation (the cost shown), or skip. Each lead shows the instructions' version it started
 * with and its brief or "no handover"; opened, its brief, the recap it started with and its own recap, in place.
 */
export default function LeadTab() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getLeadView(), `lead-view:${version}:${staff}`);
  const [latest, setLatest] = useState<{ version: number; view: LeadView } | null>(null);
  const [code, setCode] = useState<{ command: string; name: string } | null>(null);
  const [revoking, setRevoking] = useState<LeadConversation | null>(null);
  const [asking, setAsking] = useState<Predecessor | null>(null);
  const [opened, setOpened] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // What an event or a save read since the last load, until the next one.
  const view = latest !== null && latest.version === version ? latest.view : loaded.data;
  const reload = () => void getLeadView().then((next) => setLatest({ version, view: next }), () => undefined);
  // The view changes when its code is exchanged in a terminal: follow the agents' events, and poll while one waits.
  useEventRefresh(ofFamilies(["agent."]), reload, { active: staff && (view?.waiting.length ?? 0) > 0, fallbackMs: 5_000 });
  const when = (v: string | null) => (v ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)) : "—");
  const usd = (v: number | null) => (v === null ? t("common.notMeasured") : new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(v));

  const act = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      setVersion((v) => v + 1);
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const create = () => act(async () => {
    setAsking(null);
    const made = await createLeadConversation();
    setCode({ command: made.command, name: made.session.name });
  });

  // A predecessor with no handover: ask first, make it from its conversation or skip it (the recap alone).
  const startNew = () => {
    const before = view?.predecessor ?? null;
    if (before !== null && !before.handover) setAsking(before);
    else void create();
  };

  const makeHandover = () => asking && act(async () => {
    const { run } = await queueHandoverRun(asking.id);
    snackbar.show({ message: t("settings.lead.ask.queued", { name: asking.label, run: run.id }), severity: "success", testId: "lead-handover-queued" });
    setAsking(null);
  });

  const handoverCell = (s: LeadConversation) => (
    <Stack sx={{ gap: 0.25, alignItems: "flex-start" }} data-testid={`lead-row-${s.id}-handover`}>
      <span>{s.handover === null ? t("settings.lead.noHandover")
        : s.handover.how === "late" ? t("settings.lead.handoverLate", { when: when(s.handover.at) })
          : t("settings.lead.handoverWritten", { when: when(s.handover.at) })}</span>
      {s.handover === null && s.handover_run !== null && (
        <Box component="span" sx={{ color: "text.secondary", typography: "caption" }}>
          {t("settings.lead.handoverRun", { run: s.handover_run.id, status: s.handover_run.status })}
        </Box>
      )}
      <Button size="small" onClick={() => setOpened((now) => (now === s.id ? null : s.id))} aria-expanded={opened === s.id} data-testid={`lead-row-${s.id}-open`}>
        {opened === s.id ? t("settings.lead.close") : t("settings.lead.open")}
      </Button>
    </Stack>
  );

  const revoke = () => revoking && act(async () => {
    const { session } = await revokeAgentSession(revoking.id);
    setRevoking(null);
    snackbar.show({ message: t("settings.lead.revoked", { name: session.label }), severity: "success", testId: "lead-revoked" });
  });

  const conversation = (lead: LeadConversation, testId: string) => (lead.conversation === null ? (
    <span data-testid={testId}>{t("settings.lead.notSynced")}</span>
  ) : (
    <Stack direction="row" sx={{ gap: 1, alignItems: "baseline", flexWrap: "wrap" }} data-testid={testId}>
      <Link component={RouterLink} to={`/projects/${encodeURIComponent(lead.conversation.project)}/conversations/${lead.conversation.id}`} data-testid={`${testId}-link`}>
        {t("settings.lead.openConversation")}
      </Link>
      <span data-testid={`${testId}-cost`}>{usd(lead.conversation.cost_usd)}</span>
    </Stack>
  ));

  const columns: DataTableColumn<LeadConversation, PastColumn>[] = [
    {
      id: "lead", header: t("settings.lead.columns.lead"), dir: "ltr",
      render: (s) => (
        <Stack sx={{ gap: 0.25 }}>
          <Box component="span" sx={{ fontWeight: 600 }}>{s.name}</Box>
          <Box component="span" sx={{ fontFamily: "monospace", fontSize: "caption.fontSize", color: "text.secondary", overflowWrap: "anywhere" }}>{s.conversation_id}</Box>
        </Stack>
      ),
    },
    { id: "started", header: t("settings.lead.columns.started"), render: (s) => when(s.exchanged_at) },
    { id: "ended", header: t("settings.lead.columns.ended"), render: (s) => when(s.revoked_at) },
    {
      id: "how", header: t("settings.lead.columns.how"),
      render: (s) => (s.ended_how === "handover" ? t("settings.lead.how.handover", { name: s.next?.label ?? "—" })
        : s.ended_how === "revoked" ? t("settings.lead.how.revoked", { by: s.revoked_by }) : t(`settings.agents.states.${s.state}`)),
    },
    {
      id: "chain", header: t("settings.lead.columns.chain"), dir: "ltr",
      render: (s) => t("settings.lead.chain", { previous: s.previous?.label ?? "—", next: s.next?.label ?? "—" }),
    },
    {
      id: "instructions", header: t("settings.lead.columns.instructions"),
      render: (s) => <span data-testid={`lead-row-${s.id}-instructions`}>{s.instructions_version === null ? "—" : t("settings.lead.version", { version: s.instructions_version })}</span>,
    },
    { id: "handover", header: t("settings.lead.columns.handover"), render: handoverCell },
    { id: "conversation", header: t("settings.lead.columns.conversation"), render: (s) => conversation(s, `lead-past-${s.id}-conversation`) },
  ];

  if (!staff) {
    return (
      <Paper variant="outlined" data-testid="lead-tab" sx={{ p: 3 }}>
        <InlineAlert severity="info" testId="lead-staff-only">{t("settings.lead.staffOnly")}</InlineAlert>
      </Paper>
    );
  }

  const lead = view?.lead ?? null;
  return (
    <Paper variant="outlined" data-testid="lead-tab" sx={{ p: 3 }}>
      <Stack spacing={3}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>{t("settings.lead.intro")}</Typography>
          <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={startNew} disabled={busy || view === undefined} data-testid="lead-new">
            {t("settings.lead.new")}
          </Button>
        </Stack>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="lead-error">{t("settings.lead.error")}</InlineAlert>}
        {error !== null && revoking === null && asking === null && (
          <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        {code !== null && (
          <InlineAlert severity="success" title={t("settings.lead.codeTitle", { name: code.name })} testId="lead-code">
            <Stack sx={{ gap: 1 }}>
              <span>{t("settings.lead.codeIntro", { minutes: view?.code_minutes ?? 10 })}</span>
              <CopyField
                label={t("settings.lead.command")}
                value={code.command}
                maxRows={24}
                copyLabel={t("settings.agents.copy")}
                copiedLabel={t("settings.agents.copied")}
                failedLabel={t("settings.agents.copyFailed")}
                testId="lead-code-command"
              />
              <span>{lead === null ? t("settings.lead.codeFirst") : t("settings.lead.codeHandover", { name: lead.label })}</span>
              <Box>
                <Button size="small" onClick={() => setCode(null)} data-testid="lead-code-done">{t("settings.agents.codeDone")}</Button>
              </Box>
            </Stack>
          </InlineAlert>
        )}

        <SettingsSection title={t("settings.lead.live")} testId="lead-live">
          {view === undefined ? (
            <Typography variant="body2" data-testid="lead-loading">{t("settings.lead.loading")}</Typography>
          ) : lead === null ? (
            <Typography variant="body2" data-testid="lead-none">{t("settings.lead.none")}</Typography>
          ) : (
            <Stack sx={{ gap: 1 }}>
              <Stack direction="row" sx={{ alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
                <Typography component="span" dir="ltr" sx={{ fontWeight: 600 }} data-testid="lead-live-name">{lead.name}</Typography>
                <StateBadge state="running" label={t("settings.agents.states.live")} size="small" testId="lead-live-state" />
                <Box sx={{ flex: 1 }} />
                <Button size="small" color="error" onClick={() => { setError(null); setRevoking(lead); }} data-testid="lead-live-revoke">
                  {t("settings.agents.revoke")}
                </Button>
              </Stack>
              <Typography variant="body2">{t("settings.lead.shares")}</Typography>
              <Box component="dl" sx={{ display: "grid", gridTemplateColumns: "max-content 1fr", columnGap: 2, rowGap: 0.5, m: 0, typography: "body2" }}>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.conversationId")}</Box>
                <Box component="dd" dir="ltr" sx={{ m: 0, fontFamily: "monospace", overflowWrap: "anywhere" }} data-testid="lead-live-conversation-id">{lead.conversation_id}</Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.conversation")}</Box>
                <Box component="dd" sx={{ m: 0 }}>{conversation(lead, "lead-live-conversation")}</Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.started")}</Box>
                <Box component="dd" sx={{ m: 0 }}>{when(lead.exchanged_at)}</Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.previous")}</Box>
                <Box component="dd" sx={{ m: 0 }} data-testid="lead-live-previous">
                  {lead.previous === null ? t("settings.lead.noPrevious") : <span dir="ltr">{lead.previous.label}</span>}
                </Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.lastCall")}</Box>
                <Box component="dd" sx={{ m: 0 }}>
                  {lead.last_call_at === null ? "—" : <>{when(lead.last_call_at)}{" · "}<Box component="span" dir="ltr" sx={{ fontFamily: "monospace", overflowWrap: "anywhere" }}>{lead.last_call}</Box></>}
                </Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.instructions")}</Box>
                <Box component="dd" sx={{ m: 0 }} data-testid="lead-live-instructions">
                  {lead.instructions_version === null ? "—" : t("settings.lead.version", { version: lead.instructions_version })}
                  {view?.instructions.version != null && lead.instructions_version !== view.instructions.version
                    ? ` · ${t("settings.lead.instructionsMoved", { version: view.instructions.version })}` : ""}
                </Box>
                <Box component="dt" sx={{ color: "text.secondary" }}>{t("settings.lead.fields.handover")}</Box>
                <Box component="dd" sx={{ m: 0 }}>{handoverCell(lead)}</Box>
              </Box>
              {opened === lead.id && <LeadOpened id={lead.id} when={when} usd={usd} onClose={() => setOpened(null)} />}
            </Stack>
          )}
          {(view?.waiting ?? []).map((w) => (
            <Typography key={w.id} variant="body2" sx={{ color: "text.secondary" }} data-testid={`lead-waiting-${w.id}`}>
              {t("settings.lead.waiting", { name: w.label, when: when(w.code_expires_at) })}
            </Typography>
          ))}
        </SettingsSection>

        {view !== undefined && (
          <AwayForm
            key={`${lead?.id ?? "none"}:${lead?.away?.set_at ?? ""}:${lead?.away?.on ?? ""}`}
            lead={lead}
            boxes={view.boxes}
            when={when}
            onSaved={(next) => setLatest({ version, view: next })}
          />
        )}

        {view !== undefined && (
          <InstructionsForm key={`${view.instructions.version ?? "none"}`} current={view.instructions} when={when} onSaved={reload} />
        )}

        <SettingsSection title={t("settings.lead.past")} description={t("settings.lead.pastIntro")} testId="lead-past">
          <DataTable<LeadConversation, PastColumn>
            columns={columns}
            rows={view?.past ?? []}
            rowId={(s) => String(s.id)}
            loading={loaded.loading && view === undefined}
            loadingLabel={t("settings.lead.loading")}
            emptyLabel={t("settings.lead.pastEmpty")}
            density="dense"
            ariaLabel={t("settings.lead.past")}
            testId="lead-past-table"
          />
          {opened !== null && (view?.past ?? []).some((p) => p.id === opened) && (
            <LeadOpened id={opened} when={when} usd={usd} onClose={() => setOpened(null)} />
          )}
        </SettingsSection>
      </Stack>
      <ConfirmDialog
        open={revoking !== null}
        onClose={() => setRevoking(null)}
        onConfirm={() => void revoke()}
        title={t("settings.agents.revokeTitle", { name: revoking?.label ?? "" })}
        message={error ?? t("settings.lead.revokeIntro")}
        confirmLabel={t("settings.agents.revoke")}
        cancelLabel={t("register.cancel")}
        tone="destructive"
        busy={busy}
        testId="lead-revoke"
      />
      {asking !== null && (
        <HandoverAsk before={asking} busy={busy} error={error} usd={usd} onMake={() => void makeHandover()} onSkip={() => void create()}
          onClose={() => { setAsking(null); setError(null); }} />
      )}
    </Paper>
  );
}

type HandoverAskProps = {
  before: Predecessor;
  busy: boolean;
  error: string | null;
  usd: (v: number | null) => string;
  onMake: () => void;
  onSkip: () => void;
  onClose: () => void;
};

/** The predecessor has no handover: make it from its conversation (a headless fork, with its cost), or skip it. */
function HandoverAsk({ before, busy, error, usd, onMake, onSkip, onClose }: HandoverAskProps) {
  const { t, i18n } = useTranslation();
  const estimate = useLoad(() => getHandoverEstimate(before.id), `handover-estimate:${before.id}`);
  const e = estimate.data;
  const running = before.handover_run !== null && LIVE_RUN.includes(before.handover_run.status);
  const tokens = (n: number | null) => (n === null ? t("common.notMeasured") : new Intl.NumberFormat(i18n.language).format(n));
  return (
    <BaseDialog open onClose={onClose} title={t("settings.lead.ask.title", { name: before.label })} width="sm" testId="lead-ask"
      actions={(
        <>
          <Button onClick={onClose} disabled={busy} data-testid="lead-ask-cancel">{t("register.cancel")}</Button>
          <Button onClick={onSkip} disabled={busy} data-testid="lead-ask-skip">{t("settings.lead.ask.skip")}</Button>
          <Button variant="contained" onClick={onMake} disabled={busy || running || e === undefined || !e.available} data-testid="lead-ask-make">
            {e?.cost_usd != null ? t("settings.lead.ask.makeCost", { cost: usd(e.cost_usd) }) : t("settings.lead.ask.make")}
          </Button>
        </>
      )}>
      <Stack sx={{ gap: 1.5 }}>
        <Typography variant="body2">{t(before.live ? "settings.lead.ask.introLive" : "settings.lead.ask.intro", { name: before.label })}</Typography>
        {running && <InlineAlert severity="info" testId="lead-ask-running">{t("settings.lead.ask.running", { run: before.handover_run?.id })}</InlineAlert>}
        {estimate.error !== undefined && <InlineAlert severity="error" testId="lead-ask-error">{t("settings.lead.ask.estimateError")}</InlineAlert>}
        {e === undefined && estimate.error === undefined && <Typography variant="body2" data-testid="lead-ask-loading">{t("settings.lead.ask.loading")}</Typography>}
        {e !== undefined && (e.available ? (
          <Typography variant="body2" data-testid="lead-ask-cost">
            {t("settings.lead.ask.cost", { cost: usd(e.cost_usd), context: tokens(e.context), model: e.model || "—" })}
            {e.model_from !== "" && <>{" "}{t("settings.lead.ask.modelFrom")} <span dir="auto" data-testid="lead-ask-model-from">{e.model_from}</span></>}
          </Typography>
        ) : (
          <InlineAlert severity="warning" testId="lead-ask-unavailable"><span dir="auto">{e.reason}</span></InlineAlert>
        ))}
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.lead.ask.skipHelp")}</Typography>
        {error !== null && <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-ask-refused"><span dir="auto">{error}</span></InlineAlert>}
      </Stack>
    </BaseDialog>
  );
}

type LeadOpenedProps = { id: number; when: (v: string | null) => string; usd: (v: number | null) => string; onClose: () => void };

/** One lead opened in place: its brief (every version's latest), the recap and instructions it started with, its own recap. */
function LeadOpened({ id, when, usd, onClose }: LeadOpenedProps) {
  const { t } = useTranslation();
  const detail = useLoad(() => getLeadDetail(id), `lead-detail:${id}`);
  const [recap, setRecap] = useState<{ text?: string; error?: boolean; loading?: boolean }>({});
  const d = detail.data;
  const brief = d?.handovers[0] ?? null;
  const loadRecap = async () => {
    setRecap({ loading: true });
    try {
      setRecap({ text: (await getLeadRecap(id)).markdown });
    } catch {
      setRecap({ error: true });
    }
  };
  return (
    <Box sx={{ mt: 2, p: 2, border: 1, borderColor: "divider", borderRadius: 1 }} data-testid={`lead-opened-${id}`}>
      <Stack sx={{ gap: 2 }}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 1 }}>
          <Typography variant="subtitle1" component="h3" dir="ltr" sx={{ flex: 1 }}>{d?.name ?? "…"}</Typography>
          <Button size="small" onClick={onClose} data-testid={`lead-opened-${id}-close`}>{t("settings.lead.close")}</Button>
        </Stack>
        {detail.error !== undefined && <InlineAlert severity="error" testId={`lead-opened-${id}-error`}>{t("settings.lead.detailError")}</InlineAlert>}
        {d !== undefined && (
          <>
            <Stack sx={{ gap: 0.75 }}>
              <Typography variant="subtitle2" component="h4">{t("settings.lead.opened.handover")}</Typography>
              {brief === null ? (
                <Typography variant="body2" data-testid={`lead-opened-${id}-no-handover`}>{t("settings.lead.opened.noHandover")}</Typography>
              ) : (
                <>
                  <Typography variant="body2" data-testid={`lead-opened-${id}-handover-meta`}>
                    {brief.how === "late"
                      ? t("settings.lead.opened.late", { by: brief.by, when: when(brief.at), cost: usd(d.handover_run?.cost_usd ?? null) })
                      : t("settings.lead.opened.written", { by: brief.by, when: when(brief.at) })}
                    {" "}{t("settings.lead.opened.versions", { version: brief.version, total: d.handovers.length })}
                  </Typography>
                  {brief.how === "late" && d.handover_conversation !== null && (
                    <Link component={RouterLink} to={`/projects/${encodeURIComponent(d.handover_conversation.project)}/conversations/${d.handover_conversation.id}`} data-testid={`lead-opened-${id}-handover-conversation`}>
                      {t("settings.lead.opened.lateConversation")}
                    </Link>
                  )}
                  <Box component="pre" dir="auto" sx={textBox} data-testid={`lead-opened-${id}-handover`}>{brief.text}</Box>
                </>
              )}
            </Stack>
            <Stack sx={{ gap: 0.75 }}>
              <Typography variant="subtitle2" component="h4">{t("settings.lead.opened.startedWith")}</Typography>
              <Typography variant="body2" data-testid={`lead-opened-${id}-started`}>
                {d.instructions_version === null ? t("settings.lead.opened.noInstructions") : t("settings.lead.opened.instructions", { version: d.instructions_version })}
                {" "}{d.start_recap?.of ? t("settings.lead.opened.recapOf", { name: d.start_recap.of.label }) : t("settings.lead.opened.noRecap")}
                {d.start_recap?.cut ? ` ${t("settings.lead.opened.cut", { cut: d.start_recap.cut })}` : ""}
              </Typography>
              {d.start_recap_text !== "" && <Box component="pre" dir="auto" sx={textBox} data-testid={`lead-opened-${id}-start-recap`}>{d.start_recap_text}</Box>}
            </Stack>
            <Stack sx={{ gap: 0.75, alignItems: "flex-start" }}>
              <Typography variant="subtitle2" component="h4">{t("settings.lead.opened.recap")}</Typography>
              <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.lead.opened.recapHelp")}</Typography>
              {recap.text === undefined ? (
                <Button size="small" variant="outlined" onClick={() => void loadRecap()} disabled={recap.loading} data-testid={`lead-opened-${id}-load-recap`}>
                  {t("settings.lead.opened.loadRecap")}
                </Button>
              ) : (
                <Box component="pre" dir="auto" sx={{ ...textBox, alignSelf: "stretch" }} data-testid={`lead-opened-${id}-recap`}>{recap.text}</Box>
              )}
              {recap.error && <InlineAlert severity="error" testId={`lead-opened-${id}-recap-error`}>{t("settings.lead.opened.recapError")}</InlineAlert>}
            </Stack>
          </>
        )}
      </Stack>
    </Box>
  );
}

type InstructionsFormProps = { current: Instructions; when: (v: string | null) => string; onSaved: () => void };

/** The standing instructions: the text the start line carries in the lead's system prompt; each save a new version. */
function InstructionsForm({ current, when, onSaved }: InstructionsFormProps) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [text, setText] = useState(current.text);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const dirty = text.trim() !== current.text.trim();
  useUnsavedWorkGuard(dirty);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      const saved = await saveInstructions(text);
      snackbar.show({ message: t("settings.lead.instructions.saved", { version: saved.version }), severity: "success", testId: "lead-instructions-saved" });
      onSaved();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Box component="form" onSubmit={(e) => void submit(e)} noValidate data-testid="lead-instructions">
      <SettingsSection title={t("settings.lead.instructions.title")} description={t("settings.lead.instructions.intro")} testId="lead-instructions-section">
        <Stack sx={{ gap: 1.5, maxWidth: 960 }}>
          <Typography variant="body2" data-testid="lead-instructions-version">
            {current.version === null ? t("settings.lead.instructions.none")
              : t("settings.lead.instructions.current", { version: current.version, by: current.by, when: when(current.at) })}
          </Typography>
          <TextInputField label={t("settings.lead.instructions.field")} value={text} onChange={setText} multiline rows={10} dir="auto"
            helperText={t("settings.lead.instructions.help")} disabled={busy} testId="lead-instructions-text" />
          {refused !== null && <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-instructions-refused"><span dir="auto">{refused}</span></InlineAlert>}
          <Box>
            <Button type="submit" variant="contained" disabled={busy || !dirty || text.trim() === ""} aria-busy={busy || undefined} data-testid="lead-instructions-save">
              {t("settings.lead.instructions.save")}
            </Button>
          </Box>
        </Stack>
      </SettingsSection>
    </Box>
  );
}

type AwayFormProps = {
  lead: LeadConversation | null;
  boxes: AwayBox[];
  when: (v: string | null) => string;
  onSaved: (view: LeadView) => void;
};

/** Away mode's form: the live lead's grant, saved as a whole. Without a live lead there is nobody to grant. */
function AwayForm({ lead, boxes, when, onSaved }: AwayFormProps) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const grant = lead?.away ?? null;
  const [on, setOn] = useState(grant?.on ?? false);
  const [ticked, setTicked] = useState<string[]>(boxes.filter((b) => grant?.boxes[b.box]).map((b) => b.box));
  const [until, setUntil] = useState(grant?.on ? toField(grant.until) : "");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const none = lead === null;
  const before = { on: grant?.on ?? false, ticked: boxes.filter((b) => grant?.boxes[b.box]).map((b) => b.box), until: grant?.on ? toField(grant.until) : "" };
  const order = (keys: string[]) => boxes.filter((b) => keys.includes(b.box)).map((b) => b.box).join();
  const dirty = on !== before.on || until !== before.until || order(ticked) !== order(before.ticked);
  useUnsavedWorkGuard(dirty && !none);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      const next = await setAway({ on, boxes: boxes.filter((b) => ticked.includes(b.box)).map((b) => b.box), until: on ? fromField(until) : null });
      onSaved(next);
      snackbar.show({ message: t(on ? "settings.lead.away.savedOn" : "settings.lead.away.savedOff"), severity: "success", testId: "lead-away-saved" });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const status = grant === null ? t("settings.lead.away.noLead")
    : grant.on ? (grant.until === null ? t("settings.lead.away.statusOn") : t("settings.lead.away.statusOnUntil", { when: when(grant.until) }))
      : grant.ended ? t("settings.lead.away.statusEnded", { when: when(grant.until) }) : t("settings.lead.away.statusOff");

  return (
    <Box component="form" onSubmit={(e) => void submit(e)} noValidate data-testid="lead-away">
      <SettingsSection title={t("settings.lead.away.title")} description={t("settings.lead.away.intro")} testId="lead-away-section">
        <Stack sx={{ gap: 2, maxWidth: 720 }}>
          <Typography variant="body2" data-testid="lead-away-status">
            {status}
            {grant !== null && grant.set_at !== null && grant.set_by !== "" ? ` ${t("settings.lead.away.setBy", { by: grant.set_by, when: when(grant.set_at) })}` : ""}
          </Typography>
          <SwitchField
            label={t("settings.lead.away.switch")}
            checked={on}
            onChange={setOn}
            help={t("settings.lead.away.switchHelp")}
            size="medium"
            disabled={none || busy}
            testId="lead-away-on"
          />
          <Stack sx={{ gap: 1 }} role="group" aria-label={t("settings.lead.away.boxes")}>
            <Typography variant="subtitle2" component="span">{t("settings.lead.away.boxes")}</Typography>
            {boxes.map((b) => (
              <CheckboxField
                key={b.box}
                label={t(`settings.lead.box.${b.box}.name`, { defaultValue: b.name })}
                checked={b.available && ticked.includes(b.box)}
                onChange={(checked) => setTicked((now) => (checked ? [...now, b.box] : now.filter((k) => k !== b.box)))}
                help={t(`settings.lead.box.${b.box}.help`, { defaultValue: b.what })}
                disabled={none || busy || !b.available}
                testId={`lead-away-box-${b.box}`}
              />
            ))}
          </Stack>
          <TextInputField
            label={t("settings.lead.away.until")}
            value={until}
            onChange={setUntil}
            helperText={t("settings.lead.away.untilHelp")}
            type="datetime-local"
            dir="ltr"
            disabled={none || busy || !on}
            testId="lead-away-until"
          />
          <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("settings.lead.away.never")}</Typography>
          {refused !== null && (
            <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-away-refused"><span dir="auto">{refused}</span></InlineAlert>
          )}
          <Box>
            <Button type="submit" variant="contained" disabled={none || busy || !dirty} aria-busy={busy || undefined} data-testid="lead-away-save">
              {t("settings.lead.away.save")}
            </Button>
          </Box>
        </Stack>
      </SettingsSection>
    </Box>
  );
}
