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
import { createLeadConversation, getLeadView, setAway, type AwayBox, type LeadConversation, type LeadView } from "../../api/lead";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { CheckboxField, CopyField, SettingsSection, SwitchField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

type PastColumn = "lead" | "started" | "ended" | "how" | "chain" | "conversation";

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
    const made = await createLeadConversation();
    setCode({ command: made.command, name: made.session.name });
  });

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
          <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => void create()} disabled={busy} data-testid="lead-new">
            {t("settings.lead.new")}
          </Button>
        </Stack>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="lead-error">{t("settings.lead.error")}</InlineAlert>}
        {error !== null && revoking === null && (
          <InlineAlert severity="error" title={t("settings.agents.refused")} testId="lead-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        {code !== null && (
          <InlineAlert severity="success" title={t("settings.lead.codeTitle", { name: code.name })} testId="lead-code">
            <Stack sx={{ gap: 1 }}>
              <span>{t("settings.lead.codeIntro", { minutes: view?.code_minutes ?? 10 })}</span>
              <CopyField
                label={t("settings.lead.command")}
                value={code.command}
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
              </Box>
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
    </Paper>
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
