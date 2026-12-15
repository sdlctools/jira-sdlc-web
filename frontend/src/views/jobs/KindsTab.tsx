import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { JOB_ENVIRONMENTS, addKind, checkSkill, editKind, listKinds, removeKind, type AppDrive, type AgentRole, type JobEnvironmentKind, type JobKind, type JobKinds, type KindFields, type SkillCheck } from "../../api/jobs";
import { getTeams, type TeamRole } from "../../api/teams";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

/** The card's form: the team as its id's text ("" for the station's default). */
type Form = {
  skill: string; name: string; title: string; purpose: string; manager_seat: TeamRole; agent_role: AgentRole;
  team: string; drive: AppDrive; args: string; environment: JobEnvironmentKind;
};
type Dialog = { kind: "add"; form: Form; checked: SkillCheck | null } | { kind: "edit"; of: JobKind; form: Form; checked: SkillCheck | null };

const EMPTY: Form = { skill: "", name: "", title: "", purpose: "", manager_seat: "manager", agent_role: "reviewer", team: "", drive: "fresh", args: "", environment: "main" };
const formOf = (k: JobKind): Form => ({
  skill: k.skill, name: k.name, title: k.title, purpose: k.purpose, manager_seat: k.manager_seat, agent_role: k.agent_role,
  team: k.defaults.team === null ? "" : String(k.defaults.team.id), drive: k.defaults.drive, args: k.defaults.args,
  environment: k.defaults.environment,
});
/** What a write sends: on Add, a blank name, title or purpose is left to the skill's frontmatter. */
const fieldsOf = (form: Form, adding: boolean): KindFields => {
  const text = (value: string) => (adding && value.trim() === "" ? undefined : value.trim());
  return {
    skill: form.skill.trim(), name: text(form.name), title: text(form.title), purpose: text(form.purpose),
    manager_seat: form.manager_seat, agent_role: form.agent_role, team: form.team === "" ? null : Number(form.team),
    drive: form.drive, args: form.args.trim(), environment: form.environment,
  };
};

/**
 * **Jobs → Kinds** (JSW-63): the job kinds, each a skill added on purpose and its card. The app never looks for skills
 * on the machine: **Add kind** takes the skill's name as Claude Code invokes it (`architecture-review`,
 * `plugin:skill`) or its folder's path, and checks that one skill (it exists, its frontmatter, whether it declares the
 * jsw job contract). The card keeps its title and purpose, the manager's seat and its agents' role, and the defaults
 * New job fills in (team, who drives, arguments, JSW-101 the environment). The skill stays where it is; the card points at it. Staff edit and
 * remove a kind; a removed kind's jobs stay readable.
 */
export default function KindsTab() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => listKinds(), `job-kinds:${version}`);
  const [kept, setKept] = useState<JobKinds | null>(null);
  if (loaded.data !== undefined && loaded.data !== kept) setKept(loaded.data);
  const data = loaded.data ?? kept;
  useEventRefresh(ofFamilies(["job_kind."]), () => setVersion((v) => v + 1));
  const teams = useLoad(() => getTeams(), "teams");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [removing, setRemoving] = useState<JobKind | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reload = () => setVersion((v) => v + 1);

  const open = (next: Dialog) => {
    setError(null);
    setDialog(next);
  };
  const setForm = (form: Form) => dialog !== null && setDialog({ ...dialog, form, checked: form.skill === dialog.form.skill ? dialog.checked : null });

  const check = async () => {
    if (dialog === null || dialog.form.skill.trim() === "") return;
    setError(null);
    try {
      setDialog({ ...dialog, checked: await checkSkill(dialog.form.skill.trim()) });
    } catch (cause) {
      setError(refusalText(cause));
    }
  };

  const save = async () => {
    if (dialog === null) return;
    setBusy(true);
    setError(null);
    try {
      const kind = dialog.kind === "add" ? await addKind(fieldsOf(dialog.form, true)) : await editKind(dialog.of.id, fieldsOf(dialog.form, false));
      setDialog(null);
      snackbar.show({ message: t(dialog.kind === "add" ? "jobs.kinds.added" : "jobs.kinds.saved", { name: kind.name }), severity: "success", testId: "kinds-saved" });
      reload();
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (removing === null) return;
    setBusy(true);
    try {
      await removeKind(removing.id);
      snackbar.show({ message: t("jobs.kinds.removed", { name: removing.name }), severity: "success", testId: "kinds-removed" });
      setRemoving(null);
      reload();
    } catch (cause) {
      snackbar.show({ message: refusalText(cause), severity: "error", testId: "kinds-refused" });
    } finally {
      setBusy(false);
    }
  };

  const seatLabel = (seat: string) => t(`teams.roles.${seat}`);
  const form = dialog?.form;

  return (
    <Stack sx={{ gap: 2 }} data-testid="kinds-tab">
      <Stack direction="row" sx={{ gap: 2, alignItems: "flex-start" }}>
        <Typography variant="body2" sx={{ color: "text.secondary", flexGrow: 1 }}>
          {t("jobs.kinds.intro", { key: data?.contract.key ?? "jsw-job", version: data?.contract.version ?? "1" })}
        </Typography>
        {staff && (
          <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => open({ kind: "add", form: EMPTY, checked: null })} data-testid="kinds-add">
            {t("jobs.kinds.add")}
          </Button>
        )}
      </Stack>
      {data === null && loaded.error !== undefined && <InlineAlert severity="error" testId="kinds-error">{t("jobs.kinds.error")}</InlineAlert>}
      {data === null && loaded.error === undefined && <LoadingLine testId="kinds-loading">{t("jobs.kinds.loading")}</LoadingLine>}
      {data !== null && data.kinds.length === 0 && <EmptyState testId="kinds-empty">{t("jobs.kinds.empty")}</EmptyState>}
      {data !== null && data.kinds.length > 0 && (
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "repeat(2, minmax(0, 1fr))" }, alignItems: "start" }} data-testid="kinds-grid">
          {data.kinds.map((kind) => (
            <KindCard key={kind.id} kind={kind} staff={staff} seatLabel={seatLabel} onEdit={() => open({ kind: "edit", of: kind, form: formOf(kind), checked: null })} onRemove={() => setRemoving(kind)} />
          ))}
        </Box>
      )}
      {dialog !== null && form !== undefined && (
        <FormDialog
          open
          onClose={() => setDialog(null)}
          onSubmit={() => void save()}
          title={dialog.kind === "add" ? t("jobs.kinds.addTitle") : t("jobs.kinds.editTitle", { name: dialog.of.name })}
          submitLabel={dialog.kind === "add" ? t("jobs.kinds.addSubmit") : t("jobs.kinds.save")}
          cancelLabel={t("jobs.dialogCancel")}
          submitDisabled={form.skill.trim() === "" || (dialog.kind === "edit" && (form.name.trim() === "" || form.title.trim() === ""))}
          busy={busy}
          submitNote={error !== null ? <span dir="auto">{error}</span> : undefined}
          width="sm"
          testId="kinds-dialog"
        >
          <Stack sx={{ gap: 2 }}>
            <Stack direction="row" sx={{ gap: 1, alignItems: "flex-start" }}>
              <Box sx={{ flexGrow: 1 }}>
                <TextInputField label={t("jobs.kinds.fields.skill")} value={form.skill} onChange={(skill) => setForm({ ...form, skill })} helperText={t("jobs.kinds.help.skill")} dir="ltr" monospace testId="kinds-dialog-skill" />
              </Box>
              <Button onClick={() => void check()} disabled={form.skill.trim() === ""} sx={{ mt: 1 }} data-testid="kinds-dialog-check">{t("jobs.kinds.check")}</Button>
            </Stack>
            {dialog.checked !== null && <CheckAlert checked={dialog.checked} testId="kinds-dialog-checked" />}
            <TextInputField label={t("jobs.kinds.fields.name")} value={form.name} onChange={(name) => setForm({ ...form, name })} helperText={t("jobs.kinds.help.name")} dir="ltr" testId="kinds-dialog-name" />
            <TextInputField label={t("jobs.kinds.fields.title")} value={form.title} onChange={(title) => setForm({ ...form, title })} helperText={dialog.kind === "add" ? t("jobs.kinds.help.title") : undefined} dir="auto" testId="kinds-dialog-title" />
            <TextInputField label={t("jobs.kinds.fields.purpose")} value={form.purpose} onChange={(purpose) => setForm({ ...form, purpose })} helperText={dialog.kind === "add" ? t("jobs.kinds.help.purpose") : undefined} dir="auto" multiline rows={2} testId="kinds-dialog-purpose" />
            <Stack direction="row" sx={{ gap: 2, flexWrap: "wrap" }}>
              <SelectField label={t("jobs.kinds.fields.managerSeat")} value={form.manager_seat} onChange={(seat) => setForm({ ...form, manager_seat: seat as TeamRole })} options={(data?.seats ?? ["manager"]).map((s) => ({ value: s, label: seatLabel(s) }))} testId="kinds-dialog-manager-seat" />
              <SelectField label={t("jobs.kinds.fields.agentRole")} value={form.agent_role} onChange={(role) => setForm({ ...form, agent_role: role as AgentRole })} options={(data?.agent_roles ?? ["reviewer"]).map((s) => ({ value: s, label: seatLabel(s) }))} testId="kinds-dialog-agent-role" />
            </Stack>
            <Typography variant="subtitle2" component="h3">{t("jobs.kinds.defaultsTitle")}</Typography>
            <SelectField label={t("jobs.fields.team")} value={form.team} onChange={(team) => setForm({ ...form, team })} options={[{ value: "", label: t("jobs.teamDefault") }, ...(teams.data?.teams ?? []).map((team) => ({ value: String(team.id), label: team.name }))]} optionDir="ltr" testId="kinds-dialog-team" />
            <SelectField label={t("jobs.fields.drive")} value={form.drive} onChange={(drive) => setForm({ ...form, drive: drive as AppDrive })} options={(["fresh", "continue"] as const).map((d) => ({ value: d, label: t(`jobs.drives.${d}`) }))} testId="kinds-dialog-drive" />
            <TextInputField label={t("jobs.fields.args")} value={form.args} onChange={(args) => setForm({ ...form, args })} helperText={t("jobs.help.args")} dir="ltr" testId="kinds-dialog-args" />
            <SelectField label={t("jobs.fields.environment")} value={form.environment} onChange={(environment) => setForm({ ...form, environment: environment as JobEnvironmentKind })} options={(data?.environments ?? JOB_ENVIRONMENTS).map((e) => ({ value: e, label: t(`jobs.environments.${e}`) }))} helperText={t(`jobs.help.environment.${form.environment}`)} testId="kinds-dialog-environment" />
          </Stack>
        </FormDialog>
      )}
      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        onConfirm={() => void remove()}
        title={t("jobs.kinds.removeTitle", { name: removing?.name ?? "" })}
        message={t("jobs.kinds.removeConfirm", { count: removing?.jobs ?? 0 })}
        confirmLabel={t("jobs.kinds.remove")}
        cancelLabel={t("jobs.dialogCancel")}
        tone="destructive"
        busy={busy}
        testId="kinds-remove-dialog"
      />
    </Stack>
  );
}

/** A skill's check in words: found where, its frontmatter's name, the contract, how it's invoked, its problems. */
function CheckAlert({ checked, testId }: { checked: SkillCheck; testId: string }) {
  const { t } = useTranslation();
  if (!checked.found) {
    return <InlineAlert severity="error" title={t("jobs.kinds.notFound")} testId={testId}><span dir="auto">{checked.problems[0]}</span></InlineAlert>;
  }
  return (
    <InlineAlert severity={checked.problems.length > 0 ? "warning" : "success"} title={t("jobs.kinds.found", { where: checked.where })} testId={testId}>
      <Box component="span" dir="ltr" sx={{ fontFamily: "monospace", display: "block" }}>{checked.path}</Box>
      <span>{checked.contract ? t("jobs.kinds.contractYes") : t("jobs.kinds.contractNo")}</span>
      {checked.problems.map((p) => <Box key={p} component="span" dir="auto" sx={{ display: "block" }}>{p}</Box>)}
    </InlineAlert>
  );
}

function KindCard({ kind, staff, seatLabel, onEdit, onRemove }: { kind: JobKind; staff: boolean; seatLabel: (seat: string) => string; onEdit: () => void; onRemove: () => void }) {
  const { t } = useTranslation();
  const headingId = useId();
  const testId = `kinds-${kind.name}`;
  const c = kind.check;
  return (
    <Paper component="section" variant="outlined" aria-labelledby={headingId} data-testid={testId} sx={{ p: 2 }}>
      <Stack sx={{ gap: 1.5 }}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap" }}>
          <Typography id={headingId} variant="subtitle1" component="h2" dir="auto" sx={{ fontWeight: 600 }}>{kind.title}</Typography>
          <Box component="span" dir="ltr" sx={{ color: "text.secondary", fontFamily: "monospace" }}>{kind.name}</Box>
          <Box sx={{ flexGrow: 1 }} />
          {staff && (
            <>
              <Button size="small" onClick={onEdit} aria-label={t("jobs.kinds.editOne", { name: kind.name })} data-testid={`${testId}-edit`}>{t("jobs.kinds.edit")}</Button>
              <Button size="small" color="error" onClick={onRemove} aria-label={t("jobs.kinds.removeOne", { name: kind.name })} data-testid={`${testId}-remove`}>{t("jobs.kinds.remove")}</Button>
            </>
          )}
        </Stack>
        {kind.purpose && <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }} data-testid={`${testId}-purpose`}>{kind.purpose}</Typography>}
        {!c.found && <InlineAlert severity="error" title={t("jobs.kinds.notFound")} testId={`${testId}-missing`}><span dir="auto">{c.problems[0]}</span></InlineAlert>}
        {c.found && c.problems.length > 0 && (
          <InlineAlert severity="warning" testId={`${testId}-problems`}>{c.problems.map((p) => <Box key={p} component="span" dir="auto" sx={{ display: "block" }}>{p}</Box>)}</InlineAlert>
        )}
        <KeyValueList
          testId={`${testId}-card`}
          rows={[
            { id: "skill", label: t("jobs.kinds.fields.skill"), value: kind.skill, dir: "ltr" as const },
            ...(c.found ? [{ id: "where", label: t("jobs.kinds.where"), value: `${c.where} · ${c.path ?? ""}`, dir: "ltr" as const }] : []),
            ...(c.found ? [{ id: "invoke", label: t("jobs.kinds.invoke"), value: c.invoke || t("jobs.kinds.followed") }] : []),
            ...(c.found ? [{ id: "contract", label: t("jobs.kinds.contract"), value: c.contract ? t("jobs.kinds.contractYes") : t("jobs.kinds.contractNo") }] : []),
            { id: "seats", label: t("jobs.kinds.seats"), value: t("jobs.kinds.seatsValue", { manager: seatLabel(kind.manager_seat), agents: seatLabel(kind.agent_role) }) },
            { id: "team", label: t("jobs.fields.team"), value: kind.defaults.team?.name ?? t("jobs.teamDefault") },
            { id: "drive", label: t("jobs.fields.drive"), value: t(`jobs.drives.${kind.defaults.drive}`) },
            { id: "args", label: t("jobs.fields.args"), value: kind.defaults.args || "—", dir: "ltr" as const },
            { id: "environment", label: t("jobs.fields.environment"), value: t(`jobs.environments.${kind.defaults.environment}`) },
            { id: "jobs", label: t("jobs.kinds.jobs"), value: String(kind.jobs), dir: "ltr" as const },
          ]}
        />
      </Stack>
    </Paper>
  );
}
