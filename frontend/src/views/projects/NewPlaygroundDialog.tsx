import { useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { newPlayground } from "../../api/workspace";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { playgroundPath, validPlaygroundName } from "./playgroundFormat";

type Props = {
  open: boolean;
  onClose: () => void;
  /** The project it is made in; absent, the dialog asks for one of `projects` (/active's). */
  slug?: string;
  projects?: { slug: string; name: string }[];
  testId: string;
};

/**
 * **New playground** (JSW-122): a name (the plugin's rule, checked here and again by the server), and on /active a
 * project. The server queues its make (`repos.sh playground <name>`, then `./stack start`); its page then follows it.
 */
export default function NewPlaygroundDialog({ open, onClose, slug, projects = [], testId }: Props) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [picked, setProject] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  // The list may arrive after the dialog mounts: the first project until one is picked.
  const project = picked || (projects[0]?.slug ?? "");
  const target = slug ?? project;
  const valid = validPlaygroundName(name);

  const close = () => {
    if (busy) return;
    setName("");
    setRefused(null);
    onClose();
  };

  const submit = async () => {
    if (!valid || target === "") return;
    setBusy(true);
    setRefused(null);
    try {
      const made = await newPlayground(target, name);
      setName("");
      onClose();
      void navigate(playgroundPath(target, made.id));
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <FormDialog
      open={open}
      onClose={close}
      onSubmit={() => void submit()}
      title={t("playgrounds.new")}
      submitLabel={t("playgrounds.create")}
      cancelLabel={t("playgrounds.cancel")}
      submitDisabled={!valid || target === ""}
      busy={busy}
      testId={testId}
    >
      <Stack sx={{ gap: 2 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("playgrounds.newIntro")}</Typography>
        {slug === undefined && (
          <SelectField
            label={t("playgrounds.project")}
            value={project}
            onChange={setProject}
            options={projects.map((p) => ({ value: p.slug, label: p.name }))}
            optionDir="auto"
            testId={`${testId}-project`}
          />
        )}
        <TextInputField
          label={t("playgrounds.name")}
          value={name}
          onChange={(value) => setName(value.trim())}
          helperText={name !== "" && !valid ? t("playgrounds.nameInvalid") : t("playgrounds.nameHelp")}
          error={name !== "" && !valid}
          dir="ltr"
          monospace
          testId={`${testId}-name`}
        />
        {refused !== null && (
          <InlineAlert severity="error" title={t("playgrounds.refused")} testId={`${testId}-refused`}>
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
      </Stack>
    </FormDialog>
  );
}
