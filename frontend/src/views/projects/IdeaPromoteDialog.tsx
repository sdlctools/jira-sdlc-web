import { useState } from "react";
import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import DeleteOutlineRoundedIcon from "@mui/icons-material/DeleteOutlineRounded";

import { IMPACTS, URGENCIES, type Impact, type Urgency } from "../../api/backlog";
import { refusalText } from "../../api/client";
import type { IdeaDetail, PromoteItem } from "../../api/ideas";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { IconAction } from "../../design-system/components/toolbars";
import { whatOf } from "../shared/ideaFormat";

type Props = {
  idea: IdeaDetail;
  /** Promotes the items; a refusal rejects, shown in the dialog. */
  onPromote: (items: PromoteItem[]) => Promise<void>;
  onClose: () => void;
  testId: string;
};

type Draft = { key: number; title: string; what: string; why: string; urgency: Urgency; impact: Impact };

/**
 * **Promote an idea into backlog items** (JSW-53): one or more, the first filled from the idea (its title, and what from
 * its words and body), more added or taken out. The items are made new, each pointing back to the idea.
 */
export default function IdeaPromoteDialog({ idea, onPromote, onClose, testId }: Props) {
  const { t } = useTranslation();
  const blank = (key: number, over: Partial<Draft> = {}): Draft => ({ key, title: "", what: "", why: "", urgency: "soon", impact: "medium", ...over });
  const [drafts, setDrafts] = useState<Draft[]>(() => [blank(0, { title: idea.title, what: whatOf(idea) })]);
  const [next, setNext] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const edit = (key: number, over: Partial<Draft>) => setDrafts((before) => before.map((d) => (d.key === key ? { ...d, ...over } : d)));

  const submit = () => {
    setBusy(true);
    setError(null);
    onPromote(drafts.map(({ title, what, why, urgency, impact }) => ({ title: title.trim(), what, why, urgency, impact })))
      .then(onClose, (cause: unknown) => setError(refusalText(cause))).finally(() => setBusy(false));
  };

  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={submit}
      title={t("ideas.promote.title")}
      submitLabel={t("ideas.promote.submit", { count: drafts.length })}
      cancelLabel={t("register.cancel")}
      submitDisabled={busy || drafts.some((d) => d.title.trim() === "")}
      busy={busy}
      width="sm"
      testId={testId}
    >
      <Stack sx={{ gap: 2, pt: 1 }}>
        <Typography variant="body2">{t("ideas.promote.intro")}</Typography>
        {error !== null && (
          <InlineAlert severity="error" title={t("ideas.refused")} testId={`${testId}-error`}>
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        {drafts.map((draft, index) => (
          <Stack key={draft.key} component="fieldset" sx={{ gap: 1.5, m: 0, p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }} data-testid={`${testId}-item-${index}`}>
            <Stack direction="row" component="legend" sx={{ px: 0.5, alignItems: "center", gap: 1 }}>
              <Typography variant="subtitle2" component="span">{t("ideas.promote.item", { n: index + 1 })}</Typography>
              {drafts.length > 1 && (
                <IconAction label={t("ideas.promote.remove", { n: index + 1 })} onClick={() => setDrafts((before) => before.filter((d) => d.key !== draft.key))}
                  testId={`${testId}-remove-${index}`}>
                  <DeleteOutlineRoundedIcon fontSize="small" />
                </IconAction>
              )}
            </Stack>
            <TextInputField label={t("backlog.fields.title")} value={draft.title} onChange={(title) => edit(draft.key, { title })} dir="auto" testId={`${testId}-title-${index}`} />
            <TextInputField label={t("backlog.fields.what")} helperText={t("ideas.form.markdown")} value={draft.what} onChange={(what) => edit(draft.key, { what })}
              multiline rows={3} dir="auto" testId={`${testId}-what-${index}`} />
            <TextInputField label={t("backlog.fields.why")} value={draft.why} onChange={(why) => edit(draft.key, { why })} multiline rows={2} dir="auto" testId={`${testId}-why-${index}`} />
            <Stack direction={{ xs: "column", sm: "row" }} sx={{ gap: 2 }}>
              <SelectField label={t("backlog.fields.urgency")} value={draft.urgency} onChange={(v) => edit(draft.key, { urgency: v as Urgency })} fullWidth
                options={URGENCIES.map((u) => ({ value: u, label: t(`backlog.urgency.${u}`) }))} testId={`${testId}-urgency-${index}`} />
              <SelectField label={t("backlog.fields.impact")} value={draft.impact} onChange={(v) => edit(draft.key, { impact: v as Impact })} fullWidth
                options={IMPACTS.map((i) => ({ value: i, label: t(`backlog.impact.${i}`) }))} testId={`${testId}-impact-${index}`} />
            </Stack>
          </Stack>
        ))}
        <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} sx={{ alignSelf: "start" }}
          onClick={() => { setDrafts((before) => [...before, blank(next)]); setNext((n) => n + 1); }} data-testid={`${testId}-add`}>
          {t("ideas.promote.add")}
        </Button>
      </Stack>
    </FormDialog>
  );
}
