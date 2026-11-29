import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import {
  AGENT_SCOPES, STATION_SCOPES, createAgentSession, getAgentSessions, revokeAgentSession, takeLeadSeat,
  type AgentRole, type AgentScope, type AgentSession, type AgentState,
} from "../../api/agents";
import { refusalText } from "../../api/client";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar, type StateBadgeState } from "../../design-system/components/feedback";
import { CheckboxField, CopyField, SelectField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { useLoad } from "../shared/useLoad";

type Column = "name" | "role" | "lane" | "scopes" | "state" | "last" | "actions";
type Draft = { role: AgentRole; label: string; lane: string; scopes: AgentScope[]; hours: string };

const BADGE: Record<AgentState, StateBadgeState> = {
  live: "running", waiting: "waiting", code_expired: "idle", expired: "idle", revoked: "cancelled",
};
const ENDED: AgentState[] = ["code_expired", "expired", "revoked"];
const draftFor = (hours: number): Draft => ({ role: "manager", label: "", lane: "", scopes: ["read", "run", "answer"], hours: String(hours) });
/** Whether a role may hold a scope: `plan` is a lead's; a station (JSW-45) reads, `read` and `sync` only. */
const allowed = (role: AgentRole, scope: AgentScope) =>
  role === "station" ? STATION_SCOPES.includes(scope) : !(scope === "plan" && role === "manager");
/** A station starts with both of its scopes; leaving it, a role starts from the manager's defaults. */
const withRole = (draft: Draft, role: AgentRole): Draft => ({
  ...draft, role,
  scopes: role === "station" ? [...STATION_SCOPES] : draft.role === "station" ? ["read", "run", "answer"] : draft.scopes,
});

/**
 * **Settings → Agents** (`/settings/agents`, JSW-41): the coding assistants that drive jira-sdlc through the API. Staff
 * create a session (a role, a manager's lane, its scopes, a label, an expiry) and get its start code once: single use,
 * ten minutes; the agent trades it for its token. The table lists the sessions (who, role, lane, scopes, last call)
 * and revokes one. The lead seat says who may plan (the user, or a lead agent) and takes it back for the user. A
 * **station** session (JSW-45) is what a hub reads this station with: `read` and `sync` only, no lane, never the seat.
 */
export default function AgentsTab() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getAgentSessions(), `agent-sessions:${version}:${staff}`);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [code, setCode] = useState<{ code: string; name: string } | null>(null);
  const [revoking, setRevoking] = useState<AgentSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const data = loaded.data;
  const when = (v: string | null) => (v ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)) : "—");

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

  const create = () => draft && act(async () => {
    const lane = draft.lane.split(/[\s,]+/).filter(Boolean);
    const made = await createAgentSession({
      role: draft.role, label: draft.label.trim() || undefined, lane: draft.role === "manager" ? lane : [],
      scopes: draft.scopes.filter((s) => allowed(draft.role, s)),
      expires_hours: Number(draft.hours) || undefined,
    });
    setDraft(null);
    setCode({ code: made.code, name: made.session.name });
  });

  const revoke = () => revoking && act(async () => {
    const { session } = await revokeAgentSession(revoking.id);
    setRevoking(null);
    snackbar.show({ message: t("settings.agents.revoked", { name: session.label }), severity: "success", testId: "agents-revoked" });
  });

  const takeSeat = () => act(async () => {
    await takeLeadSeat();
    snackbar.show({ message: t("settings.agents.seatTaken"), severity: "success", testId: "agents-seat-taken" });
  });

  const columns: DataTableColumn<AgentSession, Column>[] = [
    {
      id: "name", header: t("settings.agents.columns.name"), dir: "ltr",
      render: (s) => (
        <Stack sx={{ gap: 0.25 }}>
          <Box component="span" sx={{ fontWeight: 600 }}>{s.name}{s.holds_seat ? ` · ${t("settings.agents.holdsSeat")}` : ""}</Box>
          <Box component="span" sx={{ fontSize: "caption.fontSize", color: "text.secondary" }}>
            {t("settings.agents.until", { when: when(s.expires_at) })}
          </Box>
        </Stack>
      ),
    },
    { id: "role", header: t("settings.agents.columns.role"), render: (s) => t(`settings.agents.roles.${s.role}`) },
    { id: "lane", header: t("settings.agents.columns.lane"), dir: "ltr", render: (s) => (s.role !== "manager" ? "—" : s.lane.join(", ") || t("settings.agents.anyIssue")) },
    { id: "scopes", header: t("settings.agents.columns.scopes"), dir: "ltr", render: (s) => s.scopes.join(" ") || "—" },
    {
      id: "state", header: t("settings.agents.columns.state"),
      render: (s) => <StateBadge state={BADGE[s.state]} label={t(`settings.agents.states.${s.state}`)} size="small" testId={`agent-${s.id}-state`} />,
    },
    {
      id: "last", header: t("settings.agents.columns.last"),
      render: (s) => (s.last_call_at ? (
        <Stack sx={{ gap: 0.25 }}>
          <span>{when(s.last_call_at)}</span>
          <Box component="span" dir="ltr" sx={{ fontFamily: "monospace", fontSize: "caption.fontSize", color: "text.secondary", overflowWrap: "anywhere" }}>{s.last_call}</Box>
        </Stack>
      ) : "—"),
    },
    {
      id: "actions", header: t("settings.agents.columns.actions"),
      render: (s) => (ENDED.includes(s.state) ? null : (
        <Button size="small" color="error" onClick={() => setRevoking(s)} aria-label={t("settings.agents.revokeOne", { name: s.label })} data-testid={`agent-${s.id}-revoke`}>
          {t("settings.agents.revoke")}
        </Button>
      )),
    },
  ];

  const toggle = (scope: AgentScope) => (on: boolean) =>
    setDraft((d) => (d === null ? d : { ...d, scopes: on ? [...d.scopes, scope] : d.scopes.filter((s) => s !== scope) }));

  if (!staff) {
    return (
      <Paper variant="outlined" data-testid="agents-tab" sx={{ p: 3 }}>
        <InlineAlert severity="info" testId="agents-staff-only">{t("settings.agents.staffOnly")}</InlineAlert>
      </Paper>
    );
  }

  return (
    <Paper variant="outlined" data-testid="agents-tab" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>{t("settings.agents.intro")}</Typography>
          <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => { setError(null); setDraft(draftFor(data?.default_hours ?? 12)); }} data-testid="agents-new">
            {t("settings.agents.new")}
          </Button>
        </Stack>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="agents-error">{t("settings.agents.error")}</InlineAlert>}
        {error !== null && draft === null && revoking === null && (
          <InlineAlert severity="error" title={t("settings.agents.refused")} testId="agents-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        {code !== null && (
          <InlineAlert severity="success" title={t("settings.agents.codeTitle", { name: code.name })} testId="agents-code">
            <Stack sx={{ gap: 1 }}>
              <span>{t("settings.agents.codeIntro", { minutes: data?.code_minutes ?? 10 })}</span>
              <CopyField
                label={t("settings.agents.code")}
                value={code.code}
                copyLabel={t("settings.agents.copy")}
                copiedLabel={t("settings.agents.copied")}
                failedLabel={t("settings.agents.copyFailed")}
                testId="agents-code-value"
              />
              <Box>
                <Button size="small" onClick={() => setCode(null)} data-testid="agents-code-done">{t("settings.agents.codeDone")}</Button>
              </Box>
            </Stack>
          </InlineAlert>
        )}
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }} data-testid="agents-seat">
          <Typography variant="subtitle2" component="h2">{t("settings.agents.seat")}</Typography>
          <Typography variant="body2" sx={{ flex: 1 }} data-testid="agents-seat-holder">
            {data === undefined ? "…" : data.seat.holder === "user" ? t("settings.agents.seatUser") : t("settings.agents.seatAgent", { name: data.seat.label })}
          </Typography>
          {data?.seat.holder === "agent" && (
            <Button size="small" variant="outlined" onClick={() => void takeSeat()} disabled={busy} data-testid="agents-take-seat">
              {t("settings.agents.takeSeat")}
            </Button>
          )}
        </Stack>
        <DataTable<AgentSession, Column>
          columns={columns}
          rows={data?.sessions ?? []}
          rowId={(s) => String(s.id)}
          loading={loaded.loading}
          loadingLabel={t("settings.agents.loading")}
          emptyLabel={t("settings.agents.empty")}
          density="dense"
          ariaLabel={t("nav.settingsAgents")}
          testId="agents-table"
        />
      </Stack>
      <FormDialog
        open={draft !== null}
        onClose={() => setDraft(null)}
        onSubmit={() => void create()}
        title={t("settings.agents.newTitle")}
        submitLabel={t("settings.agents.create")}
        cancelLabel={t("register.cancel")}
        submitDisabled={draft === null || draft.scopes.length === 0}
        busy={busy}
        testId="agents-form"
      >
        {draft !== null && (
          <Stack sx={{ gap: 2 }}>
            <Typography variant="body2">{t("settings.agents.newIntro")}</Typography>
            {error !== null && (
              <InlineAlert severity="error" title={t("settings.agents.refused")} testId="agents-form-refused"><span dir="auto">{error}</span></InlineAlert>
            )}
            <SelectField
              label={t("settings.agents.fields.role")}
              value={draft.role}
              onChange={(role) => setDraft(withRole(draft, role as AgentRole))}
              options={(["manager", "lead", "station"] as const).map((r) => ({ value: r, label: t(`settings.agents.roles.${r}`) }))}
              helperText={t(`settings.agents.help.${draft.role}`)}
              fullWidth
              testId="agents-form-role"
            />
            <TextInputField
              label={t("settings.agents.fields.label")}
              value={draft.label}
              onChange={(label) => setDraft({ ...draft, label })}
              helperText={t("settings.agents.help.label")}
              dir="ltr"
              testId="agents-form-label"
            />
            {draft.role === "manager" && (
              <TextInputField
                label={t("settings.agents.fields.lane")}
                value={draft.lane}
                onChange={(lane) => setDraft({ ...draft, lane })}
                helperText={t("settings.agents.help.lane")}
                dir="ltr"
                monospace
                testId="agents-form-lane"
              />
            )}
            <Stack sx={{ gap: 0.5 }} role="group" aria-label={t("settings.agents.fields.scopes")}>
              <Typography variant="subtitle2" component="span">{t("settings.agents.fields.scopes")}</Typography>
              {AGENT_SCOPES.map((scope) => (
                <CheckboxField
                  key={scope}
                  label={<><Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{scope}</Box>{" · "}{t(`settings.agents.scopes.${scope}`)}</>}
                  checked={draft.scopes.includes(scope) && allowed(draft.role, scope)}
                  onChange={toggle(scope)}
                  disabled={!allowed(draft.role, scope)}
                  size="small"
                  testId={`agents-form-scope-${scope}`}
                />
              ))}
              <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("settings.agents.help.never")}</Typography>
            </Stack>
            <TextInputField
              label={t("settings.agents.fields.hours")}
              value={draft.hours}
              onChange={(hours) => setDraft({ ...draft, hours })}
              helperText={t("settings.agents.help.hours")}
              type="number"
              dir="ltr"
              testId="agents-form-hours"
            />
          </Stack>
        )}
      </FormDialog>
      <ConfirmDialog
        open={revoking !== null}
        onClose={() => setRevoking(null)}
        onConfirm={() => void revoke()}
        title={t("settings.agents.revokeTitle", { name: revoking?.label ?? "" })}
        message={error ?? t("settings.agents.revokeIntro")}
        confirmLabel={t("settings.agents.revoke")}
        cancelLabel={t("register.cancel")}
        tone="destructive"
        busy={busy}
        testId="agents-revoke"
      />
    </Paper>
  );
}
