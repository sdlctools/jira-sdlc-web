import { useState } from "react";
import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { LINK_KINDS, listIdeas, type IdeaDetail, type IdeaFields, type IdeaLinkIds, type LinkKind } from "../../api/ideas";
import { ChipsAutocomplete } from "../../design-system/components/autocompletes";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { useLoad } from "../shared/useLoad";
import { parseRefs } from "./backlogFormat";

type Props = {
  slug: string;
  /** The idea edited; absent, a new one is added. */
  idea?: IdeaDetail;
  /** Saves the fields and the links (every kind, each replacing that kind); a refusal rejects, shown in the dialog. */
  onSave: (fields: IdeaFields & { title: string }, links: Required<IdeaLinkIds>) => Promise<void>;
  onClose: () => void;
  testId: string;
};

/** An idea as a link field's chip: its number and title, unique within the project. */
const optionOf = (idea: { id: number; title: string }) => `#${idea.id} ${idea.title}`;

/**
 * **Add or edit an idea** (JSW-53): its title, the user's words and the design (both Markdown), its refs, and its links
 * to the project's other ideas (depends on, an alternative to, part of).
 */
export default function IdeaDialog({ slug, idea, onSave, onClose, testId }: Props) {
  const { t } = useTranslation();
  const [title, setTitle] = useState(idea?.title ?? "");
  const [words, setWords] = useState(idea?.words ?? "");
  const [body, setBody] = useState(idea?.body ?? "");
  const [refs, setRefs] = useState((idea?.refs ?? []).join("\n"));
  const [links, setLinks] = useState<Record<LinkKind, string[]>>(() => ({
    depends_on: (idea?.links.depends_on ?? []).map(optionOf),
    alternative_to: (idea?.links.alternative_to ?? []).map(optionOf),
    part_of: (idea?.links.part_of ?? []).map(optionOf),
  }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loaded = useLoad(() => listIdeas(slug), `ideas-links:${slug}`);
  const others = (loaded.data?.ideas ?? []).filter((other) => other.id !== idea?.id);
  // An option's id: the list's ideas, and the links already there (one the list no longer has keeps its id).
  const ids = new Map<string, number>([...others, ...LINK_KINDS.flatMap((kind) => idea?.links[kind] ?? [])].map((o) => [optionOf(o), o.id]));

  const submit = () => {
    setBusy(true);
    setError(null);
    const picked = (kind: LinkKind) => links[kind].map((o) => ids.get(o)).filter((id): id is number => id !== undefined);
    onSave(
      { title: title.trim(), words, body, refs: parseRefs(refs) },
      { depends_on: picked("depends_on"), alternative_to: picked("alternative_to"), part_of: picked("part_of") },
    ).then(onClose, (cause: unknown) => setError(refusalText(cause))).finally(() => setBusy(false));
  };

  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={submit}
      title={idea === undefined ? t("ideas.form.addTitle") : t("ideas.form.editTitle")}
      submitLabel={idea === undefined ? t("ideas.form.add") : t("ideas.form.save")}
      cancelLabel={t("register.cancel")}
      submitDisabled={title.trim() === "" || busy}
      busy={busy}
      width="sm"
      testId={testId}
    >
      <Stack sx={{ gap: 2, pt: 1 }}>
        {error !== null && (
          <InlineAlert severity="error" title={t("ideas.refused")} testId={`${testId}-error`}>
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        <TextInputField label={t("ideas.fields.title")} value={title} onChange={setTitle} dir="auto" testId={`${testId}-title`} />
        <TextInputField label={t("ideas.fields.words")} helperText={t("ideas.form.wordsHelp")} value={words} onChange={setWords} multiline rows={3} dir="auto" testId={`${testId}-words`} />
        <TextInputField label={t("ideas.fields.body")} helperText={t("ideas.form.markdown")} value={body} onChange={setBody} multiline rows={8} dir="auto" testId={`${testId}-body`} />
        <TextInputField label={t("ideas.fields.refs")} helperText={t("ideas.form.refsHelp")} value={refs} onChange={setRefs} multiline rows={2} dir="ltr" testId={`${testId}-refs`} />
        <Typography variant="subtitle2" component="h3">{t("ideas.links.title")}</Typography>
        {LINK_KINDS.map((kind) => (
          <ChipsAutocomplete
            key={kind}
            label={t(`ideas.links.${kind}`)}
            value={links[kind]}
            onChange={(next) => setLinks((before) => ({ ...before, [kind]: next }))}
            options={others.map(optionOf)}
            freeSolo={false}
            testId={`${testId}-${kind}`}
          />
        ))}
      </Stack>
    </FormDialog>
  );
}
