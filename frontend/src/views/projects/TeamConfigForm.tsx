import { useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import CloudDownloadRoundedIcon from "@mui/icons-material/CloudDownloadRounded";

import { refusalText } from "../../api/client";
import {
  fieldErrors,
  getJiraProjects,
  getJiraStatuses,
  writeTeamConfig,
  type Board,
  type FieldErrors,
  type JiraProject,
  type SetupAction,
  type TeamConfig,
  type TeamConfigValues,
  type TeamKey,
} from "../../api/setup";
import { ChipsAutocomplete, SuggestAutocomplete, type AutocompleteOption } from "../../design-system/components/autocompletes";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SettingsSection, TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import BaseBranchPanel from "./BaseBranchPanel";
import { setupPath } from "./setupSections";

const STATUS_KEYS = ["STATUS_TODO", "STATUS_IN_PROGRESS", "STATUS_IN_REVIEW", "STATUS_DONE"] as const;
type StatusKey = (typeof STATUS_KEYS)[number];

/** jst-install 3b's table: each status's documented default and the Jira category it belongs to — an ordering hint, never the answer. */
const STATUS_HINT: Record<StatusKey, { name: string; category: string }> = {
  STATUS_TODO: { name: "To Do", category: "new" },
  STATUS_IN_PROGRESS: { name: "In Progress", category: "indeterminate" },
  STATUS_IN_REVIEW: { name: "In Review", category: "indeterminate" },
  STATUS_DONE: { name: "Done", category: "done" },
};

const narrowed = (options: AutocompleteOption[], text: string) => {
  const typed = text.trim().toLowerCase();
  // A value that is exactly an option shows them all, so it can be swapped for another.
  if (typed === "" || options.some((o) => o.value.toLowerCase() === typed)) return options;
  return options.filter((o) => o.label.toLowerCase().includes(typed));
};

type Props = { slug: string; initial: TeamConfig; branchAction: SetupAction | null; staff: boolean; onSaved?: (team: TeamConfig) => void };

/**
 * **The team config** (`.jst/jira-sdlc-tools.env`, committed and secret-free): the form the app
 * writes directly, as `jst-install` does. A key's other lines and comments stay as they were; a
 * project without `.jst/` gets the folder and its `.gitignore` too.
 *
 * **The branches are not the team file's** (JSW-148): the base and production branch are shown read-only, as the
 * project's `stack.d/STACK.md` records them (the Stack tab's survey writes it); one that records none says so and
 * points at the Stack tab. Nothing here writes them.
 *
 * **Read from Jira** (jst-install 3b) offers the projects the credential sees and the chosen
 * one's own statuses, since a status is matched literally and the documented default may not
 * exist on the board. Nothing is picked for the reader; once the board is read, a key or a
 * status it doesn't have can't be saved.
 */
export default function TeamConfigForm({ slug, initial, branchAction, staff, onSaved }: Props) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState<TeamConfigValues>(initial.values);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [projects, setProjects] = useState<JiraProject[] | null>(null);
  const [board, setBoard] = useState<Board | null>(null);
  const [boardError, setBoardError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const dirty = JSON.stringify(values) !== JSON.stringify(saved.values);
  useUnsavedWorkGuard(dirty);

  const set = (key: TeamKey) => (value: string) => setValues((v) => ({ ...v, [key]: value }));

  const loadStatuses = async (key: string) => {
    setBoardError(null);
    try {
      setBoard(await getJiraStatuses(slug, key));
    } catch (cause) {
      setBoard(null);
      setBoardError(refusalText(cause));
    }
  };

  const readJira = async () => {
    setReading(true);
    setBoardError(null);
    try {
      const found = (await getJiraProjects(slug)).projects;
      setProjects(found);
      if (found.some((p) => p.key === values.PROJECT_KEY)) await loadStatuses(values.PROJECT_KEY);
    } catch (cause) {
      setBoardError(refusalText(cause));
    } finally {
      setReading(false);
    }
  };

  const onKey = (raw: string) => {
    const key = raw.toUpperCase();
    set("PROJECT_KEY")(key);
    if (projects?.some((p) => p.key === key)) {
      if (board?.key !== key) void loadStatuses(key);
    } else {
      setBoard(null);
    }
  };

  const keyUnknown = projects !== null && values.PROJECT_KEY !== "" && !projects.some((p) => p.key === values.PROJECT_KEY);
  const liveBoard = board !== null && board.key === values.PROJECT_KEY ? board : null;
  const offBoard = (key: StatusKey) => liveBoard !== null && values[key] !== "" && !liveBoard.statuses.some((s) => s.name === values[key]);
  const statusOptions = (key: StatusKey): AutocompleteOption[] => {
    if (liveBoard === null) return [];
    const hint = STATUS_HINT[key];
    const rank = (name: string, category: string) => (name === hint.name ? 0 : category === hint.category ? 1 : 2);
    const sorted = [...liveBoard.statuses].sort((a, b) => rank(a.name, a.category) - rank(b.name, b.category));
    const options = sorted.map((s) => ({
      value: s.name,
      label: s.name,
      group: s.category === hint.category ? t("setup.team.board.fits") : t("setup.team.board.other"),
    }));
    return narrowed(options, values[key]);
  };
  const projectOptions = narrowed((projects ?? []).map((p) => ({ value: p.key, label: `${p.key} — ${p.name} (${p.type})` })), values.PROJECT_KEY);

  const complete = (["PROJECT_KEY", ...STATUS_KEYS] as TeamKey[]).every((k) => values[k].trim() !== "");
  const onTheBoard = !keyUnknown && !STATUS_KEYS.some(offBoard);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setErrors({});
    try {
      // JST_CREDENTIALS is the credentials step's to set (SecretsForm): left out, the file keeps it.
      const { JST_CREDENTIALS: _profile, ...body } = values;
      const next = await writeTeamConfig(slug, body);
      setSaved(next);
      setValues(next.values);
      onSaved?.(next);
      snackbar.show({ message: t("setup.team.saved"), severity: "success", testId: "setup-team-saved" });
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const field = (key: TeamKey) => ({
    label: key,
    value: values[key],
    onChange: set(key),
    error: errors[key] !== undefined,
    helperText: errors[key] ?? t(`setup.team.help.${key}`),
    disabled: !staff,
  });
  const statusField = (key: StatusKey) => {
    const off = offBoard(key);
    return {
      ...field(key),
      error: errors[key] !== undefined || off,
      helperText: errors[key] ?? (off ? t("setup.team.board.offBoard", { key: liveBoard?.key }) : t(`setup.team.help.${key}`)),
    };
  };

  const { base, production, error: branchesError } = saved.stack_branches;
  return (
    <Box component="form" onSubmit={submit} noValidate data-testid="setup-team">
      <SettingsSection
        title={t("setup.team.title")}
        description={
          <>
            <Box component="code" dir="ltr">{saved.path}</Box> — {saved.exists ? t("setup.team.intro") : t("setup.team.introNew")}
          </>
        }
        testId="setup-team-section"
      >
        <Stack sx={{ gap: 2 }}>
          {error !== null && (
            <InlineAlert severity="error" title={t("setup.team.refused")} testId="setup-team-error">
              <span dir="auto">{error}</span>
            </InlineAlert>
          )}
          {staff && (
            <Stack direction="row" sx={{ alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
              <Button variant="outlined" size="small" startIcon={<CloudDownloadRoundedIcon />} onClick={() => void readJira()} disabled={reading} data-testid="setup-team-read-jira">
                {t("setup.team.board.read")}
              </Button>
              <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="setup-team-board-state">
                {liveBoard !== null
                  ? t("setup.team.board.loaded", { key: liveBoard.key, n: liveBoard.statuses.length })
                  : projects !== null
                    ? t("setup.team.board.pickKey", { n: projects.length })
                    : t("setup.team.board.why")}
              </Typography>
            </Stack>
          )}
          {boardError !== null && (
            <InlineAlert severity="warning" title={t("setup.team.board.failed")} testId="setup-team-board-error">
              <span dir="auto">{boardError}</span>
            </InlineAlert>
          )}
          {projects === null ? (
            <TextInputField {...field("PROJECT_KEY")} onChange={onKey} dir="ltr" monospace testId="setup-team-PROJECT_KEY" />
          ) : (
            <SuggestAutocomplete
              {...field("PROJECT_KEY")}
              onChange={onKey}
              options={projectOptions}
              error={errors.PROJECT_KEY !== undefined || keyUnknown}
              helperText={errors.PROJECT_KEY ?? (keyUnknown ? t("setup.team.board.unknownKey") : t("setup.team.help.PROJECT_KEY"))}
              dir="ltr"
              optionDir="auto"
              testId="setup-team-PROJECT_KEY"
            />
          )}
          <TextInputField
            label="JIRA_ACCOUNT_URL"
            value={values.JIRA_ACCOUNT_URL ?? ""}
            onChange={(site) => setValues((v) => ({ ...v, JIRA_ACCOUNT_URL: site }))}
            error={errors.JIRA_ACCOUNT_URL !== undefined}
            helperText={errors.JIRA_ACCOUNT_URL ?? t("setup.team.help.JIRA_ACCOUNT_URL")}
            disabled={!staff}
            dir="ltr"
            monospace
            testId="setup-team-JIRA_ACCOUNT_URL"
          />
          {branchesError === "" ? (
            <Stack sx={{ gap: 0.5 }}>
              <KeyValueList
                testId="setup-team-branches"
                ariaLabel={t("setup.team.branches.label")}
                rows={[
                  { id: "base", label: t("setup.team.branches.base"), value: base, dir: "ltr" },
                  { id: "production", label: t("setup.team.branches.production"), value: production, dir: "ltr" },
                ]}
              />
              <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.team.branches.source")}</Typography>
            </Stack>
          ) : (
            <InlineAlert severity="warning" title={t("setup.team.branches.missingTitle")} testId="setup-team-branches-missing">
              <Stack sx={{ gap: 0.5 }}>
                <span>{t("setup.team.branches.missing")}</span>
                <Box component="span" dir="auto" sx={{ color: "text.secondary" }} data-testid="setup-team-branches-error">{branchesError}</Box>
                <Box>
                  <Link component={RouterLink} to={setupPath(slug, "stack", "setup-runs-block")} data-testid="setup-team-branches-stack">
                    {t("setup.team.branches.openStack")}
                  </Link>
                </Box>
              </Stack>
            </InlineAlert>
          )}
          {base !== "" && (
            <BaseBranchPanel
              slug={slug}
              base={base}
              production={production}
              hasLocal={saved.branches.includes(base)}
              onOrigin={saved.remote_branches.includes(base)}
              initial={branchAction}
              staff={staff}
              onCreated={(made) =>
                setSaved((s) => ({
                  ...s,
                  branches: s.branches.includes(made) ? s.branches : [...s.branches, made].sort(),
                  remote_branches: s.remote_branches.includes(made) ? s.remote_branches : [...s.remote_branches, made].sort(),
                }))
              }
            />
          )}
          <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("setup.team.statusesIntro")}</Typography>
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" } }}>
            {STATUS_KEYS.map((key) =>
              liveBoard === null ? (
                <TextInputField key={key} {...statusField(key)} dir="auto" testId={`setup-team-${key}`} />
              ) : (
                <SuggestAutocomplete key={key} {...statusField(key)} options={statusOptions(key)} dir="auto" testId={`setup-team-${key}`} />
              ),
            )}
          </Box>
          {saved.submodules.length > 0 && (
            <ChipsAutocomplete
              label="JST_MEMBERS"
              value={values.JST_MEMBERS}
              onChange={(members) => setValues((v) => ({ ...v, JST_MEMBERS: members }))}
              options={saved.submodules}
              disabled={!staff}
              testId="setup-team-JST_MEMBERS"
            />
          )}
          {errors.JST_MEMBERS !== undefined && <Typography variant="caption" sx={{ color: "error.main" }} dir="auto">{errors.JST_MEMBERS}</Typography>}
          {saved.submodules.length > 0 && <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.team.help.JST_MEMBERS")}</Typography>}
          {saved.uncommitted.length > 0 && (
            <InlineAlert severity="info" title={t("setup.team.uncommitted")} testId="setup-team-uncommitted">
              {t("setup.team.uncommittedHelp")}
              <Box component="pre" dir="ltr" sx={{ m: 0, mt: 1, fontFamily: "monospace", fontSize: "caption.fontSize", whiteSpace: "pre-wrap" }}>
                {saved.uncommitted.join("\n")}
              </Box>
            </InlineAlert>
          )}
          {staff && (
            <Box>
              <Button type="submit" variant="contained" disabled={busy || !dirty || !complete || !onTheBoard} aria-busy={busy || undefined} data-testid="setup-team-save">
                {t("setup.team.save")}
              </Button>
            </Box>
          )}
        </Stack>
      </SettingsSection>
    </Box>
  );
}
