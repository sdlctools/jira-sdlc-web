import { useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import {
  SETTABLE_STATUSES, addIdeaQuestion, answerIdeaQuestion, editIdea, getIdea, promoteIdea, setIdeaStatus, withdrawIdeaQuestion,
  type IdeaBrief, type IdeaDetail, type IdeaLinks,
} from "../../api/ideas";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { InspectorPanel } from "../../design-system/patterns/panels";
import IdeaQuestionCard from "../shared/IdeaQuestionCard";
import { IDEA_STATE } from "../shared/ideaFormat";
import SignInHint from "../shared/SignInHint";
import EpicField from "../shared/EpicField";
import { useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { ITEM_STATE } from "./backlogFormat";
import IdeaDialog from "./IdeaDialog";
import IdeaPromoteDialog from "./IdeaPromoteDialog";

type Props = {
  slug: string;
  id: number;
  /** Every write needs a staff session (the plan right, as a backlog item's triage). */
  staff: boolean;
  /** A change was saved: the list reads again. */
  onChanged: () => void;
  onOpenIdea: (id: number) => void;
  onClose: () => void;
  testId?: string;
};

/** The links an idea's panel lists, in this order: its own three kinds, then the two read the other way. */
const LINK_ROWS: readonly (keyof IdeaLinks)[] = ["depends_on", "depended_on_by", "alternative_to", "part_of", "parts"];

type Dialog = "edit" | "status" | "promote" | "question" | { withdraw: number } | null;

/**
 * **An idea's panel** (JSW-53): the user's words quoted, the design rendered, its links both ways, the conversation it
 * came from (at its moment), the backlog items it was promoted into; its questions, each open one with a box to answer
 * it; and staff's actions: edit, change its status (dropping asks why), promote, add or withdraw a question. Live: the
 * idea's events read it again.
 */
export default function IdeaPanel({ slug, id, staff, onChanged, onOpenIdea, onClose, testId = "idea" }: Props) {
  const { t, i18n } = useTranslation();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getIdea(slug, id), `idea:${slug}:${id}:${version}`);
  const [kept, setKept] = useState<IdeaDetail | null>(null);
  if (loaded.data !== undefined && kept !== loaded.data) setKept(loaded.data);
  const idea = loaded.data ?? (kept?.id === id ? kept : undefined);
  const [tab, setTab] = useState("details");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [status, setStatus] = useState("");
  const [reason, setReason] = useState("");
  const [questionText, setQuestionText] = useState("");
  const [suggestion, setSuggestion] = useState("");
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const reload = () => setVersion((v) => v + 1);
  const changed = () => {
    reload();
    onChanged();
  };
  useEventRefresh((event) => event.type.startsWith("idea.") && event.subject_type === "Idea" && event.subject_id === id, reload);

  const act = (call: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    return call().then(changed, (cause: unknown) => setError(refusalText(cause))).finally(() => setBusy(false));
  };

  if (idea === undefined) {
    return loaded.error !== undefined
      ? <InlineAlert severity="error" testId={`${testId}-error`}>{t("ideas.error")}</InlineAlert>
      : <LoadingLine testId={`${testId}-loading`}>{t("ideas.loading")}</LoadingLine>;
  }
  const button = (label: string, onClick: () => void, test: string, enabled = true) => (
    <Button size="small" variant="outlined" onClick={onClick} disabled={!staff || !enabled || busy} data-testid={`${testId}-${test}`}>{label}</Button>
  );
  const ideaLink = (other: IdeaBrief) => (
    <Link component="button" type="button" onClick={() => onOpenIdea(other.id)} data-testid={`${testId}-idea-${other.id}`} sx={{ textAlign: "start" }}>
      <span dir="auto">{other.title}</span>
    </Link>
  );
  const rows: { id: string; label: string; value: ReactNode; dir?: "ltr" | "auto" }[] = [
    { id: "source", label: t("ideas.fields.source"), value: t(`backlog.source.${idea.source}`) },
    { id: "by", label: t("ideas.fields.by"), value: idea.by, dir: "auto" },
    { id: "created", label: t("ideas.fields.created"), value: when(idea.created), dir: "ltr" },
    { id: "updated", label: t("ideas.fields.updated"), value: when(idea.updated), dir: "ltr" },
  ];
  if (idea.refs.length > 0) rows.push({ id: "refs", label: t("ideas.fields.refs"), value: idea.refs.join(", "), dir: "ltr" });
  if (idea.conversation !== null) {
    const moment = idea.moment === "" ? "" : `?moment=${encodeURIComponent(idea.moment)}`;
    rows.push({
      id: "conversation",
      label: t("ideas.fields.conversation"),
      value: (
        <>
          <Link component={RouterLink} to={`/projects/${encodeURIComponent(slug)}/conversations/${idea.conversation.id}${moment}`} data-testid={`${testId}-conversation`}>
            {t("ideas.conversation")}
          </Link>
          {idea.moment !== "" && <> · <span dir="ltr" data-testid={`${testId}-moment`}>{idea.moment}</span></>}
        </>
      ),
    });
  }
  const linkRows = LINK_ROWS.filter((kind) => idea.links[kind].length > 0);
  const open = idea.questions.filter((q) => q.status === "open").length;

  const refused = error !== null && (
    <InlineAlert severity="error" title={t("ideas.refused")} testId={`${testId}-refused`}>
      <span dir="auto">{error}</span>
    </InlineAlert>
  );
  const details = (
    <Stack sx={{ gap: 2 }}>
      {refused}
      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }} data-testid={`${testId}-actions`}>
        {button(t("ideas.actions.edit"), () => setDialog("edit"), "edit")}
        {button(t("ideas.actions.status"), () => { setStatus(""); setReason(""); setDialog("status"); }, "status", idea.status !== "promoted")}
        {button(t("ideas.actions.promote"), () => setDialog("promote"), "promote", idea.status !== "dropped")}
      </Stack>
      <SignInHint text={t("ideas.signIn")} testId={`${testId}-sign-in-hint`} />
      <EpicField slug={slug} kind="idea" id={idea.id} epic={idea.epic} staff={staff} onChanged={changed} testId={`${testId}-epic`} />
      {idea.status === "dropped" && (
        <InlineAlert severity="warning" title={t("ideas.droppedTitle")} testId={`${testId}-dropped`}>
          <span dir="auto">{idea.drop_reason}</span>
        </InlineAlert>
      )}
      {idea.words !== "" && (
        <Box>
          <Typography variant="subtitle2" component="h3">{t("ideas.fields.words")}</Typography>
          <Box component="blockquote" sx={{ m: 0, paddingInlineStart: 1.5, borderInlineStart: 3, borderColor: "divider", color: "text.secondary" }}>
            <MarkdownText markdown={idea.words} headingOffset={3} dense testId={`${testId}-words`} />
          </Box>
        </Box>
      )}
      {idea.body !== "" && (
        <Box>
          <Typography variant="subtitle2" component="h3">{t("ideas.fields.body")}</Typography>
          <MarkdownText markdown={idea.body} headingOffset={3} testId={`${testId}-body`} />
        </Box>
      )}
      {idea.items.length > 0 && (
        <Box data-testid={`${testId}-items`}>
          <Typography variant="subtitle2" component="h3">{t("ideas.promotedInto")}</Typography>
          <Stack component="ul" sx={{ m: 0, paddingInlineStart: 2.5, gap: 0.5 }}>
            {idea.items.map((item) => (
              <li key={item.id}>
                <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
                  <Link component={RouterLink} to={`/projects/${encodeURIComponent(slug)}/backlog?item=${item.id}`} data-testid={`${testId}-item-${item.id}`}>
                    <span dir="auto">{item.title}</span>
                  </Link>
                  <StateBadge state={ITEM_STATE[item.status]} label={t(`backlog.status.${item.status}`)} size="small" testId={`${testId}-item-${item.id}-status`} />
                </Stack>
              </li>
            ))}
          </Stack>
        </Box>
      )}
      {linkRows.length > 0 && (
        <Box data-testid={`${testId}-links`}>
          <Typography variant="subtitle2" component="h3">{t("ideas.links.title")}</Typography>
          <Stack sx={{ gap: 0.5 }}>
            {linkRows.map((kind) => (
              <Typography key={kind} variant="body2" component="div" data-testid={`${testId}-links-${kind}`}>
                {t(`ideas.links.${kind}`)}:{" "}
                {idea.links[kind].map((other, index) => <span key={other.id}>{index > 0 && ", "}{ideaLink(other)}</span>)}
              </Typography>
            ))}
          </Stack>
        </Box>
      )}
      <KeyValueList rows={rows} testId={`${testId}-fields`} />
    </Stack>
  );

  const questions = (
    <Stack sx={{ gap: 1.5 }}>
      {refused}
      <Stack direction="row" sx={{ gap: 1 }}>{button(t("ideas.actions.question"), () => { setQuestionText(""); setSuggestion(""); setDialog("question"); }, "add-question")}</Stack>
      <SignInHint text={t("ideas.signInAnswer")} testId={`${testId}-questions-sign-in-hint`} />
      {idea.questions.length === 0 && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("ideas.question.none")}</Typography>}
      {idea.questions.map((q) => (
        <IdeaQuestionCard
          key={q.id}
          question={q}
          staff={staff}
          onAnswer={(answer) => answerIdeaQuestion(slug, idea.id, q.number, answer).then(changed)}
          onWithdraw={() => { setReason(""); setDialog({ withdraw: q.number }); }}
          testId={`${testId}-question-${q.number}`}
        />
      ))}
    </Stack>
  );

  const withdrawing = typeof dialog === "object" && dialog !== null ? dialog.withdraw : null;
  return (
    <>
      <InspectorPanel
        title={<span dir="auto">{idea.title}</span>}
        subtitle={t("ideas.ideaId", { id: idea.id })}
        headerEnd={<StateBadge state={IDEA_STATE[idea.status]} label={t(`ideas.status.${idea.status}`)} size="small" testId={`${testId}-status-badge`} />}
        tabs={[
          { id: "details", label: t("ideas.tabs.details"), content: details },
          { id: "questions", label: open > 0 ? t("ideas.tabs.questionsOpen", { count: open }) : t("ideas.tabs.questions"), content: questions },
        ]}
        tab={tab}
        onTabChange={setTab}
        onClose={onClose}
        closeLabel={t("ideas.close")}
        ariaLabel={t("ideas.panel")}
        testId={testId}
      />
      {dialog === "edit" && (
        <IdeaDialog
          key={idea.updated}
          slug={slug}
          idea={idea}
          onSave={(fields, links) => editIdea(slug, idea.id, { ...fields, links }).then(changed)}
          onClose={() => setDialog(null)}
          testId={`${testId}-edit-dialog`}
        />
      )}
      {dialog === "promote" && (
        <IdeaPromoteDialog idea={idea} onPromote={(items) => promoteIdea(slug, idea.id, items).then(changed)} onClose={() => setDialog(null)}
          testId={`${testId}-promote-dialog`} />
      )}
      <FormDialog
        open={dialog === "status"}
        onClose={() => setDialog(null)}
        onSubmit={() => {
          setDialog(null);
          void act(() => setIdeaStatus(slug, idea.id, status, status === "dropped" ? reason.trim() : undefined));
        }}
        title={t("ideas.statusDialog.title")}
        submitLabel={t("ideas.statusDialog.submit")}
        cancelLabel={t("register.cancel")}
        submitDisabled={status === "" || (status === "dropped" && reason.trim() === "")}
        testId={`${testId}-status-dialog`}
      >
        <Stack sx={{ gap: 2, pt: 1 }}>
          <SelectField
            label={t("ideas.statusDialog.to")}
            value={status}
            onChange={setStatus}
            options={SETTABLE_STATUSES.filter((s) => s !== idea.status).map((s) => ({ value: s, label: t(`ideas.status.${s}`) }))}
            fullWidth
            testId={`${testId}-status-to`}
          />
          {status === "dropped" && (
            <TextInputField label={t("ideas.statusDialog.reason")} value={reason} onChange={setReason} multiline rows={3} dir="auto" testId={`${testId}-status-reason`} />
          )}
        </Stack>
      </FormDialog>
      <FormDialog
        open={dialog === "question"}
        onClose={() => setDialog(null)}
        onSubmit={() => {
          setDialog(null);
          setTab("questions");
          void act(() => addIdeaQuestion(slug, idea.id, questionText.trim(), suggestion));
        }}
        title={t("ideas.questionDialog.title")}
        submitLabel={t("ideas.questionDialog.submit")}
        cancelLabel={t("register.cancel")}
        submitDisabled={questionText.trim() === ""}
        testId={`${testId}-question-dialog`}
      >
        <Stack sx={{ gap: 2, pt: 1 }}>
          <TextInputField label={t("ideas.questionDialog.text")} value={questionText} onChange={setQuestionText} multiline rows={2} dir="auto" testId={`${testId}-question-text`} />
          <TextInputField label={t("ideas.questionDialog.suggestion")} helperText={t("ideas.form.markdown")} value={suggestion} onChange={setSuggestion}
            multiline rows={3} dir="auto" testId={`${testId}-question-suggestion`} />
        </Stack>
      </FormDialog>
      <FormDialog
        open={withdrawing !== null}
        onClose={() => setDialog(null)}
        onSubmit={() => {
          const n = withdrawing;
          setDialog(null);
          if (n !== null) void act(() => withdrawIdeaQuestion(slug, idea.id, n, reason.trim()));
        }}
        title={t("ideas.withdrawDialog.title", { n: withdrawing ?? "" })}
        submitLabel={t("ideas.withdrawDialog.submit")}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-withdraw-dialog`}
      >
        <Box sx={{ pt: 1 }}>
          <TextInputField label={t("ideas.withdrawDialog.reason")} value={reason} onChange={setReason} multiline rows={2} dir="auto" testId={`${testId}-withdraw-reason`} />
        </Box>
      </FormDialog>
    </>
  );
}
