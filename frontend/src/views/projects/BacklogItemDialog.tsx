import { useState } from "react";
import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { IMPACTS, SOURCES, URGENCIES, type BacklogItem, type BacklogTag, type ItemFields } from "../../api/backlog";
import { ChipsAutocomplete } from "../../design-system/components/autocompletes";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { parseRefs } from "./backlogFormat";

type Props = {
  open: boolean;
  /** The item edited; absent, a new one is added. */
  item?: BacklogItem;
  /** The project's list of tags. */
  tags: BacklogTag[];
  /** A new item's tags to begin with: the ones the list is filtered by. */
  startTags?: string[];
  /** Saves the fields; a refusal rejects, and the dialog shows the server's words. */
  onSave: (fields: ItemFields & { title: string }) => Promise<void>;
  onClose: () => void;
  testId: string;
};

/** **Add or edit a backlog item** (JSW-35): its title, what and why (Markdown), urgency, impact, source, refs and tags. */
export default function BacklogItemDialog({ open, item, tags, startTags = [], onSave, onClose, testId }: Props) {
  const { t } = useTranslation();
  const [title, setTitle] = useState(item?.title ?? "");
  const [what, setWhat] = useState(item?.what ?? "");
  const [why, setWhy] = useState(item?.why ?? "");
  const [urgency, setUrgency] = useState<string>(item?.urgency ?? "soon");
  const [impact, setImpact] = useState<string>(item?.impact ?? "medium");
  const [source, setSource] = useState<string>(item?.source ?? "human");
  const [refs, setRefs] = useState((item?.refs ?? []).join("\n"));
  const [itemTags, setItemTags] = useState(item?.tags ?? startTags);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = () => {
    setBusy(true);
    setError(null);
    onSave({
      title: title.trim(), what, why, urgency: urgency as ItemFields["urgency"], impact: impact as ItemFields["impact"],
      source: source as ItemFields["source"], refs: parseRefs(refs), tags: itemTags,
    }).then(onClose, (cause: unknown) => setError(refusalText(cause))).finally(() => setBusy(false));
  };

  return (
    <FormDialog
      open={open}
      onClose={onClose}
      onSubmit={submit}
      title={item === undefined ? t("backlog.form.addTitle") : t("backlog.form.editTitle")}
      submitLabel={item === undefined ? t("backlog.form.add") : t("backlog.form.save")}
      cancelLabel={t("register.cancel")}
      submitDisabled={title.trim() === "" || busy}
      busy={busy}
      testId={testId}
    >
      <Stack sx={{ gap: 2, pt: 1 }}>
        {error !== null && (
          <InlineAlert severity="error" title={t("backlog.refused")} testId={`${testId}-error`}>
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        <TextInputField label={t("backlog.fields.title")} value={title} onChange={setTitle} dir="auto" testId={`${testId}-title`} />
        <TextInputField label={t("backlog.fields.what")} helperText={t("backlog.form.markdown")} value={what} onChange={setWhat} multiline rows={4} dir="auto" testId={`${testId}-what`} />
        <TextInputField label={t("backlog.fields.why")} helperText={t("backlog.form.markdown")} value={why} onChange={setWhy} multiline rows={3} dir="auto" testId={`${testId}-why`} />
        <Stack direction={{ xs: "column", sm: "row" }} sx={{ gap: 2 }}>
          <SelectField label={t("backlog.fields.urgency")} value={urgency} onChange={setUrgency} fullWidth
            options={URGENCIES.map((u) => ({ value: u, label: t(`backlog.urgency.${u}`) }))} testId={`${testId}-urgency`} />
          <SelectField label={t("backlog.fields.impact")} value={impact} onChange={setImpact} fullWidth
            options={IMPACTS.map((i) => ({ value: i, label: t(`backlog.impact.${i}`) }))} testId={`${testId}-impact`} />
          <SelectField label={t("backlog.fields.source")} value={source} onChange={setSource} fullWidth
            options={SOURCES.map((s) => ({ value: s, label: t(`backlog.source.${s}`) }))} testId={`${testId}-source`} />
        </Stack>
        <TextInputField label={t("backlog.fields.refs")} helperText={t("backlog.form.refsHelp")} value={refs} onChange={setRefs} multiline rows={2} dir="ltr" testId={`${testId}-refs`} />
        {tags.length > 0 && (
          <ChipsAutocomplete label={t("backlog.fields.tags")} value={itemTags} onChange={setItemTags} options={tags.map((tag) => tag.name)} freeSolo={false} testId={`${testId}-tags`} />
        )}
      </Stack>
    </FormDialog>
  );
}
