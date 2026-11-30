import { useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { listKinds, startJob, type AppDrive, type JobKind, type NewJob } from "../../api/jobs";
import { getTeams } from "../../api/teams";
import { listProjects } from "../../api/workspace";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { RadioGroupField, SelectField, TextInputField } from "../../design-system/components/forms";
import { useLoad } from "../shared/useLoad";
import { jobPath } from "./jobFormat";

type Source = "kind" | "prompt";
type Draft = { project: string; source: Source; kind: string; args: string; prompt: string; title: string; drive: AppDrive; team: string };

/** A kind's defaults, as the form shows them (the team as its id's text, "" for the station's default). */
const withKind = (draft: Draft, kind: JobKind | undefined): Draft =>
  kind === undefined ? { ...draft, kind: "" } : {
    ...draft, kind: String(kind.id), args: kind.defaults.args, drive: kind.defaults.drive,
    team: kind.defaults.team === null ? "" : String(kind.defaults.team.id),
  };

/** What the server takes: a kind's job with every field as the form shows it, or a prompt's. */
function newJobOf(draft: Draft): NewJob {
  const team = draft.team === "" ? null : Number(draft.team);
  const title = draft.title.trim();
  return draft.source === "kind"
    ? { kind: Number(draft.kind), args: draft.args.trim(), title, drive: draft.drive, team }
    : { prompt: draft.prompt.trim(), title, drive: draft.drive, team };
}

/**
 * **New job** (JSW-63): from a **kind** (its defaults filled in: arguments, who drives, team; each changeable) or a
 * **prompt** (an instruction written now, kept with the job: the same steps, plan card, agents and report). From the
 * Jobs section it picks the project first; from a project's Jobs tab (`slug`) the project is that one. The app drives
 * it (a fresh manager run per step, or one conversation resumed); a terminal job is started from its conversation
 * (`jsw job start --drive terminal`). Started, it opens the job's page.
 */
export default function NewJobDialog({ slug, onClose }: { slug?: string; onClose: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const kinds = useLoad(() => listKinds(), "job-kinds");
  const teams = useLoad(() => getTeams(), "teams");
  const projects = useLoad(() => (slug === undefined ? listProjects() : Promise.resolve([])), `job-projects:${slug ?? ""}`);
  const [draft, setDraft] = useState<Draft>({ project: slug ?? "", source: "kind", kind: "", args: "", prompt: "", title: "", drive: "fresh", team: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = kinds.data?.kinds ?? [];
  const kind = list.find((k) => String(k.id) === draft.kind);
  const ready = draft.project !== "" && (draft.source === "kind" ? draft.kind !== "" : draft.prompt.trim() !== "");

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
          onChange={(source) => setDraft({ ...draft, source: source as Source })}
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
      </Stack>
    </FormDialog>
  );
}
