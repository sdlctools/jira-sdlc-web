import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { inspectRepo, registerProject, type Inspection } from "../../api/setup";
import type { Project } from "../../api/types";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";

const SLUG_RE = /^[a-z0-9][a-z0-9-]{0,59}$/;
const KEY_RE = /^[A-Z][A-Z0-9_]{1,9}$/;

type Props = { open: boolean; onClose: () => void; onRegistered: (project: Project) => void };

/**
 * **Register a project** (docs/architecture.md §8, slice 1 step 1): a path on this machine, which the
 * server inspects read-only, then the slug, name and Jira key it proposes. The key comes from the
 * project's own `.jst/jira-sdlc-tools.env` when it has one, and is never guessed otherwise.
 */
export default function RegisterProjectDialog({ open, onClose, onRegistered }: Props) {
  const { t } = useTranslation();
  const [path, setPath] = useState("");
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [jiraKey, setJiraKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const close = () => {
    setPath("");
    setInspection(null);
    setError(null);
    onClose();
  };

  const onPath = (value: string) => {
    setPath(value);
    setInspection(null);
    setError(null);
  };

  const keyFromConfig = inspection?.jst.team_config?.PROJECT_KEY ?? "";
  const valid = inspection !== null && inspection.registered === null && SLUG_RE.test(slug) && name.trim() !== "" &&
    (jiraKey === "" || KEY_RE.test(jiraKey));

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      if (inspection === null) {
        const found = await inspectRepo(path.trim());
        setInspection(found);
        setPath(found.repo_path);
        setSlug(found.suggested.slug);
        setName(found.suggested.name);
        setJiraKey(found.suggested.jira_key);
      } else {
        const project = await registerProject({ slug, name: name.trim(), repo_path: inspection.repo_path, jira_key: jiraKey });
        close();
        onRegistered(project);
      }
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const team = inspection?.jst.team_config;
  return (
    <FormDialog
      open={open}
      onClose={close}
      onSubmit={() => void submit()}
      title={t("register.title")}
      submitLabel={inspection === null ? t("register.inspect") : t("register.submit")}
      cancelLabel={t("register.cancel")}
      submitDisabled={inspection === null ? path.trim() === "" : !valid}
      busy={busy}
      width="sm"
      testId="register-dialog"
    >
      <Stack sx={{ gap: 2 }}>
        <TextInputField
          label={t("register.path")}
          value={path}
          onChange={onPath}
          helperText={t("register.pathHelp")}
          dir="ltr"
          monospace
          testId="register-path"
        />
        {error !== null && (
          <InlineAlert severity="error" title={t("register.refused")} testId="register-error">
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        {inspection?.registered && (
          <InlineAlert severity="warning" testId="register-taken">
            {t("register.taken")}{" "}
            <Link component={RouterLink} to={`/projects/${inspection.registered.slug}`} onClick={close}>
              <span dir="auto">{inspection.registered.name}</span>
            </Link>
          </InlineAlert>
        )}
        {inspection !== null && (
          <>
            <KeyValueList
              testId="register-facts"
              ariaLabel={t("register.facts")}
              rows={[
                { id: "origin", label: t("register.origin"), value: inspection.origin || t("register.none"), dir: "ltr" },
                { id: "branches", label: t("register.branches"), value: inspection.branches.join(", ") || t("register.none"), dir: "ltr" },
                { id: "current", label: t("register.current"), value: inspection.current_branch || t("register.none"), dir: "ltr" },
                {
                  id: "submodules",
                  label: t("register.submodules"),
                  value: inspection.submodules.map((m) => m.path).join(", ") || t("register.none"),
                  dir: "ltr",
                },
                {
                  id: "jst",
                  label: t("register.jst"),
                  // The branches are the stack's record (stack.d/stack.conf, JSW-148, JSW-151), never the team file's.
                  value: team
                    ? inspection.stack_branches.error === ""
                      ? t("register.jstConfigured", { base: inspection.stack_branches.base, production: inspection.stack_branches.production })
                      : t("register.jstConfiguredNoBranches")
                    : inspection.jst.present
                      ? t("register.jstNoTeam")
                      : t("register.jstAbsent"),
                },
              ]}
            />
            {inspection.registered === null && (
              <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" } }}>
                <TextInputField
                  label={t("register.slug")}
                  value={slug}
                  onChange={setSlug}
                  error={!SLUG_RE.test(slug)}
                  helperText={t("register.slugHelp")}
                  dir="ltr"
                  monospace
                  testId="register-slug"
                />
                <TextInputField label={t("register.name")} value={name} onChange={setName} dir="auto" testId="register-name" />
                <TextInputField
                  label={t("register.jiraKey")}
                  value={jiraKey}
                  onChange={(v) => setJiraKey(v.toUpperCase())}
                  disabled={keyFromConfig !== ""}
                  error={jiraKey !== "" && !KEY_RE.test(jiraKey)}
                  helperText={keyFromConfig !== "" ? t("register.keyFromConfig") : t("register.keyHelp")}
                  dir="ltr"
                  monospace
                  testId="register-key"
                />
              </Box>
            )}
          </>
        )}
      </Stack>
    </FormDialog>
  );
}
