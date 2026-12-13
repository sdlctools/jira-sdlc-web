import { useState } from "react";
import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import DescriptionRoundedIcon from "@mui/icons-material/DescriptionRounded";

import { getSurveyDocument, type SurveyDocument as Doc } from "../../api/setup";
import { BaseDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";

/**
 * **The survey's document, read** (onboarding slice 4c): `stack.d/STACK.md` as the survey's branch or PR has it (JSW-132)
 * (the server reads the skill's worktree, else the branch as last fetched, else the base branch:
 * `core.setup_runs.survey_document`), drawn as Markdown with its Mermaid diagram, and where it was read.
 * Loaded when opened, again each time: the PR changes under a revision.
 */
export default function SurveyDocument({ slug, testId }: { slug: string; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [doc, setDoc] = useState<Doc | null | "error">(null);

  const show = () => {
    setOpen(true);
    setDoc(null);
    getSurveyDocument(slug).then(setDoc, () => setDoc("error"));
  };

  return (
    <>
      <Button size="small" startIcon={<DescriptionRoundedIcon />} onClick={show} data-testid={`${testId}-open`}>
        {t("setup.runs.document.open")}
      </Button>
      <BaseDialog
        open={open}
        onClose={() => setOpen(false)}
        title={t("setup.runs.document.title")}
        width="full"
        dividers
        actions={<Button onClick={() => setOpen(false)} data-testid={`${testId}-close`}>{t("setup.runs.document.close")}</Button>}
        testId={testId}
      >
        {doc === null && <LoadingLine testId={`${testId}-loading`}>{t("setup.runs.document.open")}</LoadingLine>}
        {doc === "error" && <InlineAlert severity="error" testId={`${testId}-error`}>{t("setup.runs.document.error")}</InlineAlert>}
        {doc !== null && doc !== "error" && doc.text === null && (
          <InlineAlert severity="info" testId={`${testId}-none`}>{t("setup.runs.document.none")}</InlineAlert>
        )}
        {doc !== null && doc !== "error" && doc.text !== null && (
          <>
            <Typography variant="caption" sx={{ color: "text.secondary", display: "block", mb: 1 }} data-testid={`${testId}-source`}>
              {t("setup.runs.document.source", { source: doc.source })}
            </Typography>
            <MarkdownText
              markdown={doc.text}
              headingOffset={1}
              taskLabels={{ done: t("setup.runs.document.taskDone"), open: t("setup.runs.document.taskOpen") }}
              diagramLabels={{
                diagram: t("setup.runs.document.diagram"),
                source: t("setup.runs.document.diagramSource"),
                error: t("setup.runs.document.diagramError"),
              }}
              testId={`${testId}-text`}
            />
          </>
        )}
      </BaseDialog>
    </>
  );
}
