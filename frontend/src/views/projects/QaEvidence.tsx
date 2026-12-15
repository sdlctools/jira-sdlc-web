import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { refusalText } from "../../api/client";
import { getQaEvidence, getQaText, qaFileUrl } from "../../api/qa";
import { BaseDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { useLoad } from "../shared/useLoad";
import { QA_REPORT } from "./qaState";

type Props = {
  runId: number;
  /** When the run finished: a revision's end writes the folder again, so the evidence is read again. */
  finished: string | null;
  /** The panel's heading level: the evidence's own headings sit one below it. */
  headingLevel: "h3" | "h4";
  testId: string;
};

/**
 * **A QA run's evidence** (JSW-51, `GET runs/<id>/qa/`): its report (`report.md`, drawn as Markdown), its screenshots
 * as thumbnails that open larger, its recording (the GIF), and its text files (the console's and the network's
 * errors) as they are. Every file comes from the run's `qa/` folder through the app (`runs/<id>/qa/files/<name>`).
 */
export default function QaEvidence({ runId, finished, headingLevel, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getQaEvidence(runId), `qa-evidence:${runId}:${finished ?? ""}`);
  const sub = headingLevel === "h3" ? "h4" : "h5";
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("qa.evidence.loading")}</LoadingLine>;
  if (loaded.data === undefined) {
    return (
      <InlineAlert severity="warning" title={t("qa.evidence.error")} testId={`${testId}-error`}>
        <span dir="auto">{refusalText(loaded.error)}</span>
      </InlineAlert>
    );
  }
  const evidence = loaded.data;
  const shots = evidence.files.filter((f) => f.kind === "image" && !f.gif);
  const gifs = evidence.files.filter((f) => f.kind === "image" && f.gif);
  const logs = evidence.files.filter((f) => f.kind === "text" && f.name !== QA_REPORT);
  const empty = evidence.report === null && evidence.files.length === 0;

  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ borderTop: 1, borderColor: "divider", pt: 1 }}>
      <Typography variant="subtitle2" component={sub} id={`${testId}-title`}>{t("qa.evidence.title")}</Typography>
      <Typography variant="caption" component="p" sx={{ color: "text.secondary", mb: 1 }} data-testid={`${testId}-folder`}>
        {t("qa.evidence.folder")} <span dir="ltr">{evidence.folder}</span>
      </Typography>
      {empty ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>{t("qa.evidence.empty")}</Typography>
      ) : (
        <Stack sx={{ gap: 2 }}>
          {evidence.report !== null && (
            <Box data-testid={`${testId}-report`}>
              <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{t("qa.evidence.report")}</Typography>
              <MarkdownText markdown={evidence.report} headingOffset={headingLevel === "h3" ? 4 : 5} dense testId={`${testId}-report-text`} />
            </Box>
          )}
          {shots.length > 0 && <Shots runId={runId} names={shots.map((f) => f.name)} testId={`${testId}-shots`} />}
          {gifs.length > 0 && (
            <Box data-testid={`${testId}-recordings`}>
              <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{t("qa.evidence.recording")}</Typography>
              <Stack sx={{ gap: 1 }}>
                {gifs.map((f) => (
                  <Box
                    key={f.name}
                    component="img"
                    src={qaFileUrl(runId, f.name)}
                    alt={t("qa.evidence.recordingAlt", { name: f.name })}
                    loading="lazy"
                    sx={{ maxWidth: "100%", height: "auto", border: 1, borderColor: "divider", borderRadius: 1 }}
                  />
                ))}
              </Stack>
            </Box>
          )}
          {logs.length > 0 && (
            <Box data-testid={`${testId}-logs`}>
              <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{t("qa.evidence.logs")}</Typography>
              <Stack sx={{ gap: 1.5 }}>
                {logs.map((f, i) => <TextFile key={f.name} runId={runId} name={f.name} testId={`${testId}-log-${i}`} />)}
              </Stack>
            </Box>
          )}
        </Stack>
      )}
    </Box>
  );
}

/** The screenshots, as thumbnails; one opens larger in a dialog. */
function Shots({ runId, names, testId }: { runId: number; names: string[]; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Box data-testid={testId}>
      <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{t("qa.evidence.screenshots", { count: names.length })}</Typography>
      <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexWrap: "wrap", gap: 1 }}>
        {names.map((name) => (
          <li key={name}>
            <ButtonBase
              onClick={() => setOpen(name)}
              aria-label={t("qa.evidence.openShot", { name })}
              sx={(theme) => ({
                display: "flex", flexDirection: "column", alignItems: "stretch", gap: 0.5, p: 0.5,
                border: 1, borderColor: "divider", borderRadius: 1, "&:focus-visible": { ...theme.mixins.focusRing },
              })}
              data-testid={`${testId}-open-${name}`}
            >
              <Box component="img" src={qaFileUrl(runId, name)} alt={name} loading="lazy" sx={{ width: 180, height: 112, objectFit: "cover", display: "block" }} />
              <Typography variant="caption" dir="ltr" sx={{ maxWidth: 180, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {name}
              </Typography>
            </ButtonBase>
          </li>
        ))}
      </Box>
      <BaseDialog
        open={open !== null}
        onClose={() => setOpen(null)}
        title={<span dir="ltr">{open ?? ""}</span>}
        width="full"
        actions={<Button onClick={() => setOpen(null)} data-testid={`${testId}-close`}>{t("qa.evidence.close")}</Button>}
        testId={`${testId}-dialog`}
      >
        {open !== null && (
          <Box component="img" src={qaFileUrl(runId, open)} alt={open} sx={{ maxWidth: "100%", height: "auto", display: "block", mx: "auto" }} />
        )}
      </BaseDialog>
    </Box>
  );
}

/** One text file (a console or network log), read when shown, as it is. */
function TextFile({ runId, name, testId }: { runId: number; name: string; testId: string }) {
  const { t } = useTranslation();
  const mono = useTheme().typography.fontFamilyMonospace;
  const loaded = useLoad(() => getQaText(runId, name), `qa-text:${runId}:${name}`);
  return (
    <Box data-testid={testId}>
      <Typography variant="caption" component="p" dir="ltr" sx={{ fontFamily: mono, color: "text.secondary" }}>{name}</Typography>
      {loaded.loading ? (
        <LoadingLine testId={`${testId}-loading`}>{t("qa.evidence.textLoading")}</LoadingLine>
      ) : loaded.data === undefined ? (
        <InlineAlert severity="warning" testId={`${testId}-error`}>{t("qa.evidence.textError")}</InlineAlert>
      ) : (
        <Box
          component="pre"
          dir="ltr"
          role="region"
          tabIndex={0}
          aria-label={name}
          sx={{
            m: 0, p: 1, maxHeight: 320, overflow: "auto", whiteSpace: "pre-wrap", wordBreak: "break-word",
            fontFamily: mono, fontSize: "caption.fontSize", bgcolor: "background.sunken", borderRadius: 1,
          }}
          data-testid={`${testId}-text`}
        >
          {loaded.data === "" ? t("qa.evidence.textEmpty") : loaded.data}
        </Box>
      )}
    </Box>
  );
}
