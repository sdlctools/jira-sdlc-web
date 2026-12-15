import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { getStoryQa, setStoryQa, type StoryQaKey, type StoryQaSettings } from "../../api/stories";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, SettingsSection, TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";

type Props = { slug: string; staff: boolean; testId: string };

const KEYS: StoryQaKey[] = ["JST_QA", "JST_STORY_QA_ON_REFRESH", "JST_STORY_QA_ROUNDS", "JST_QA_HOLD_TTL"];

/**
 * **Story QA** (JSW-92, Setup → Merging): the project's team-file keys the plugin's story machine reads for a story's
 * QA (`JST_QA`, `JST_STORY_QA_ON_REFRESH`, `JST_STORY_QA_ROUNDS`, `JST_QA_HOLD_TTL`; the plugin's project-config.md).
 * Empty is the plugin's default, shown beside it. Saved into `.jst/jira-sdlc-tools.env` (commit it with the project);
 * the machine reads it on its next read. Staff change it; anyone reads it.
 */
export default function StoryQaPanel({ slug, staff, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getStoryQa(slug), `story-qa:${slug}`);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("storyQa.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("storyQa.error")}</InlineAlert>;
  return <StoryQaForm slug={slug} staff={staff} initial={loaded.data} testId={testId} />;
}

function StoryQaForm({ slug, staff, initial, testId }: Props & { initial: StoryQaSettings }) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState(initial.values);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const changed = KEYS.some((k) => values[k] !== saved.values[k]);
  const save = () => {
    setBusy(true);
    setRefused(null);
    setStoryQa(slug, Object.fromEntries(KEYS.filter((k) => values[k] !== saved.values[k]).map((k) => [k, values[k]])))
      .then((next) => { setSaved(next); setValues(next.values); snackbar.show({ message: t("storyQa.saved"), severity: "success", testId: `${testId}-saved` }); },
        (cause: unknown) => setRefused(refusalText(cause)))
      .finally(() => setBusy(false));
  };
  return (
    <Box id="setup-story-qa" data-testid={testId}>
      <SettingsSection title={t("storyQa.title")} description={t("storyQa.intro")} testId={`${testId}-section`}>
        <Stack sx={{ gap: 2, maxWidth: 520 }}>
          {KEYS.map((k) => {
            const choices = saved.choices[k];
            const helper = t("storyQa.default", { value: saved.defaults[k] });
            return choices !== undefined ? (
              <SelectField key={k} label={t(`storyQa.keys.${k}`)} value={values[k]} disabled={!staff || busy}
                onChange={(v) => setValues({ ...values, [k]: v })}
                options={[{ value: "", label: t("storyQa.useDefault", { value: saved.defaults[k] }) }, ...choices.map((c) => ({ value: c, label: c }))]}
                fullWidth testId={`${testId}-${k}`} />
            ) : (
              <TextInputField key={k} label={t(`storyQa.keys.${k}`)} value={values[k]} disabled={!staff || busy} helperText={helper}
                onChange={(v) => setValues({ ...values, [k]: v })} dir="ltr" testId={`${testId}-${k}`} />
            );
          })}
          {refused !== null && <InlineAlert severity="error" testId={`${testId}-refused`}><span dir="auto">{refused}</span></InlineAlert>}
          {staff && (
            <Box>
              <Button variant="contained" disabled={busy || !changed} onClick={save} data-testid={`${testId}-save`}>{t("storyQa.save")}</Button>
            </Box>
          )}
        </Stack>
      </SettingsSection>
    </Box>
  );
}
