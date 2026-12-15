import { useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { JOB_ENVIRONMENTS, JOB_TOOLS, listKinds, startJob, type AppDrive, type JobEnvironmentKind, type JobKind, type JobTool, type NewJob } from "../../api/jobs";
import { getTeams } from "../../api/teams";
import { listProjects } from "../../api/workspace";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, RadioGroupField, SelectField, TextInputField } from "../../design-system/components/forms";
import { useLoad } from "../shared/useLoad";
import { jobPath } from "./jobFormat";

type Source = "kind" | "prompt";
type Draft = {
  project: string; source: Source; kind: string; args: string; prompt: string; title: string; drive: AppDrive; team: string;
  environment: JobEnvironmentKind; tools: JobTool[];
};

/** Every run's own tools (JSW-101): shown ticked, never a choice. */
const ALWAYS = ["Read", "Grep", "Glob", "jsw", "AskUserQuestion"] as const;
/** A worktree of its own (with or without an instance): the only place the extended boxes are offered. */
const dedicated = (environment: JobEnvironmentKind) => environment !== "main";
/** The environment changed: back in the main checkout, the extended boxes are cleared. */
const withEnvironment = (draft: Draft, environment: JobEnvironmentKind): Draft =>
  ({ ...draft, environment, tools: dedicated(environment) ? draft.tools : [] });

/** A kind's defaults, as the form shows them (the team as its id's text, "" for the station's default). */
const withKind = (draft: Draft, kind: JobKind | undefined): Draft =>
  kind === undefined ? { ...draft, kind: "" } : withEnvironment({
    ...draft, kind: String(kind.id), args: kind.defaults.args, drive: kind.defaults.drive,
    team: kind.defaults.team === null ? "" : String(kind.defaults.team.id),
  }, kind.defaults.environment);

/** What the server takes: a kind's job with every field as the form shows it, or a prompt's; the extended tools only
 * with a dedicated environment. */
function newJobOf(draft: Draft): NewJob {
  const team = draft.team === "" ? null : Number(draft.team);
  const title = draft.title.trim();
  const where = { environment: draft.environment, ...(dedicated(draft.environment) ? { tools: draft.tools } : {}) };
  return draft.source === "kind"
    ? { kind: Number(draft.kind), args: draft.args.trim(), title, drive: draft.drive, team, ...where }
    : { prompt: draft.prompt.trim(), title, drive: draft.drive, team, ...where };
}

/**
 * **New job** (JSW-63): from a **kind** (its defaults filled in: arguments, who drives, team; each changeable) or a
 * **prompt** (an instruction written now, kept with the job: the same steps, plan card, agents and report). From the
 * Jobs section it picks the project first; from a project's Jobs tab (`slug`) the project is that one. The app drives
 * it (a fresh manager run per step, or one conversation resumed); a terminal job is started from its conversation
 * (`jsw job start --drive terminal`). JSW-101: its **environment** (the kind's default, the main checkout for a
 * prompt): the main checkout, notes only; or a worktree of its own, with or without an instance, where its agents may
 * also be given a read-only shell, the web, or writing (the boxes start unticked). Started, it opens the job's page.
 */
export default function NewJobDialog({ slug, onClose }: { slug?: string; onClose: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const kinds = useLoad(() => listKinds(), "job-kinds");
  const teams = useLoad(() => getTeams(), "teams");
  const projects = useLoad(() => (slug === undefined ? listProjects() : Promise.resolve([])), `job-projects:${slug ?? ""}`);
  const [draft, setDraft] = useState<Draft>({ project: slug ?? "", source: "kind", kind: "", args: "", prompt: "", title: "", drive: "fresh", team: "", environment: "main", tools: [] });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = kinds.data?.kinds ?? [];
  const kind = list.find((k) => String(k.id) === draft.kind);
  const ready = draft.project !== "" && (draft.source === "kind" ? draft.kind !== "" : draft.prompt.trim() !== "");
  const environments = kinds.data?.environments ?? JOB_ENVIRONMENTS;
  const tools = kinds.data?.tools ?? JOB_TOOLS;
  const toggle = (tool: JobTool) => (on: boolean) =>
    setDraft({ ...draft, tools: on ? [...draft.tools.filter((x) => x !== tool), tool] : draft.tools.filter((x) => x !== tool) });
  /** The source changed: a prompt starts in the main checkout, a kind with its own default. */
  const withSource = (source: Source): Draft =>
    source === "prompt" ? withEnvironment({ ...draft, source }, "main") : withKind({ ...draft, source }, kind);

  const submit = async () => {
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      const job = await startJob(draft.project, newJobOf(draft));
      onClose();
      void navigate(jobPath(draft.project, job.id));
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={() => void submit()}
      title={t("jobs.newTitle")}
      submitLabel={t("jobs.start")}
      cancelLabel={t("jobs.dialogCancel")}
      submitDisabled={!ready}
      busy={busy}
      submitNote={error !== null ? <span dir="auto">{error}</span> : undefined}
      width="sm"
      testId="jobs-new-dialog"
    >
      <Stack sx={{ gap: 2 }}>
        {slug === undefined && (
          <SelectField
            label={t("jobs.fields.project")}
            value={draft.project}
            onChange={(project) => setDraft({ ...draft, project })}
            options={(projects.data ?? []).map((p) => ({ value: p.slug, label: p.name }))}
            emptyOption={t("jobs.pickProject")}
            fullWidth
            testId="jobs-new-project"
          />
        )}
        <RadioGroupField
          label={t("jobs.fields.source")}
          value={draft.source}
          onChange={(source) => setDraft(withSource(source as Source))}
          options={(["kind", "prompt"] as const).map((value) => ({ value, label: t(`jobs.sources.${value}`) }))}
          row
          testId="jobs-new-source"
        />
        {draft.source === "kind" ? (
          <>
            {kinds.data !== undefined && list.length === 0 && (
              <InlineAlert severity="info" testId="jobs-new-no-kinds">{t("jobs.noKinds")}</InlineAlert>
            )}
            <SelectField
              label={t("jobs.fields.kind")}
              value={draft.kind}
              onChange={(id) => setDraft(withKind(draft, list.find((k) => String(k.id) === id)))}
              options={list.map((k) => ({ value: String(k.id), label: k.check.found ? k.title : t("jobs.kindMissing", { title: k.title }) }))}
              emptyOption={t("jobs.pickKind")}
              helperText={kind?.purpose || undefined}
              fullWidth
              testId="jobs-new-kind"
            />
            <TextInputField label={t("jobs.fields.args")} value={draft.args} onChange={(args) => setDraft({ ...draft, args })} helperText={t("jobs.help.args")} dir="ltr" testId="jobs-new-args" />
          </>
        ) : (
          <TextInputField label={t("jobs.fields.prompt")} value={draft.prompt} onChange={(prompt) => setDraft({ ...draft, prompt })} helperText={t("jobs.help.prompt")} dir="auto" multiline rows={4} testId="jobs-new-prompt" />
        )}
        <TextInputField
          label={t("jobs.fields.title")}
          value={draft.title}
          onChange={(title) => setDraft({ ...draft, title })}
          helperText={draft.source === "kind" ? t("jobs.help.titleKind") : t("jobs.help.titlePrompt")}
          dir="auto"
          testId="jobs-new-title"
        />
        <SelectField
          label={t("jobs.fields.drive")}
          value={draft.drive}
          onChange={(drive) => setDraft({ ...draft, drive: drive as AppDrive })}
          options={(["fresh", "continue"] as const).map((d) => ({ value: d, label: t(`jobs.drives.${d}`) }))}
          helperText={t("jobs.help.drive")}
          testId="jobs-new-drive"
        />
        <SelectField
          label={t("jobs.fields.team")}
          value={draft.team}
          onChange={(team) => setDraft({ ...draft, team })}
          options={[{ value: "", label: t("jobs.teamDefault") }, ...(teams.data?.teams ?? []).map((team) => ({ value: String(team.id), label: team.name }))]}
          helperText={t("jobs.help.team")}
          optionDir="ltr"
          testId="jobs-new-team"
        />
        <SelectField
          label={t("jobs.fields.environment")}
          value={draft.environment}
          onChange={(environment) => setDraft(withEnvironment(draft, environment as JobEnvironmentKind))}
          options={environments.map((e) => ({ value: e, label: t(`jobs.environments.${e}`) }))}
          helperText={t(`jobs.help.environment.${draft.environment}`)}
          testId="jobs-new-environment"
        />
        <Stack sx={{ gap: 0.5 }} role="group" aria-label={t("jobs.fields.permissions")} data-testid="jobs-new-permissions">
          <Typography variant="subtitle2" component="span">{t("jobs.fields.permissions")}</Typography>
          {ALWAYS.map((tool) => (
            <CheckboxField
              key={tool}
              label={<><Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{tool}</Box>{" · "}{t("jobs.permissions.always")}</>}
              checked
              onChange={() => undefined}
              disabled
              testId={`jobs-new-always-${tool}`}
            />
          ))}
          {tools.map((tool) => (
            <CheckboxField
              key={tool}
              label={t(`jobs.permissions.tools.${tool}`)}
              checked={draft.tools.includes(tool)}
              onChange={toggle(tool)}
              help={t(`jobs.permissions.toolHelp.${tool}`)}
              disabled={!dedicated(draft.environment)}
              testId={`jobs-new-tool-${tool}`}
            />
          ))}
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            {dedicated(draft.environment) ? t("jobs.help.permissions") : t("jobs.help.permissionsMain")} {t("jobs.help.manager")}
          </Typography>
        </Stack>
      </Stack>
    </FormDialog>
  );
}
