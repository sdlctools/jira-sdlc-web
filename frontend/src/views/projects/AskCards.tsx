import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { refusalText } from "../../api/client";
import type { AskAnswer, AskDecision, AskQuestion, RunAsk } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, RadioGroupField, TextInputField } from "../../design-system/components/forms";

type Answer = (ask: RunAsk, decision: AskDecision) => Promise<void>;

/**
 * **What a run asks** (onboarding slice 4b): its pending questions and permission requests as
 * cards to answer, then what was already decided. The run waits on a pending one (its clock
 * paused) until it is answered or expires; the answer goes back into the same session.
 */
export default function RunAsks({ asks, staff, onAnswer, placed, testId }: {
  asks: RunAsk[];
  staff: boolean;
  onAnswer: Answer;
  /** The tool calls the transcript shows: a decided ask of one of them is drawn there, under its call. */
  placed?: ReadonlySet<string>;
  testId: string;
}) {
  const { t } = useTranslation();
  const pending = asks.filter((a) => a.status === "pending");
  const decided = asks.filter((a) => a.status !== "pending" && !(placed?.has(a.tool_use_id) ?? false));
  if (pending.length === 0 && decided.length === 0) return null;
  return (
    <Stack sx={{ gap: 1.5 }} data-testid={testId}>
      {pending.map((ask) =>
        ask.kind === "question" ? (
          <QuestionCard key={ask.id} ask={ask} staff={staff} onAnswer={onAnswer} testId={`${testId}-${ask.id}`} />
        ) : (
          <PermissionCard key={ask.id} ask={ask} staff={staff} onAnswer={onAnswer} testId={`${testId}-${ask.id}`} />
        ),
      )}
      {decided.length > 0 && (
        <Box component="section" aria-label={t("setup.asks.decided")}>
          <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.asks.decided")}</Typography>
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
            {decided.map((ask) => <Decided key={ask.id} ask={ask} testId={`${testId}-${ask.id}`} />)}
          </Box>
        </Box>
      )}
    </Stack>
  );
}

function CardFrame({ title, testId, children }: { title: string; testId: string; children: React.ReactNode }) {
  const headingId = `${testId}-title`;
  return (
    <Paper variant="outlined" role="group" aria-labelledby={headingId} data-testid={testId} sx={{ p: 2, borderColor: "warning.main" }}>
      <Typography variant="subtitle2" component="h4" id={headingId} sx={{ mb: 1 }}>{title}</Typography>
      {children}
    </Paper>
  );
}

function useSend(onAnswer: Answer, ask: RunAsk) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (decision: AskDecision) => {
    setBusy(true);
    setError(null);
    try {
      await onAnswer(ask, decision);
    } catch (cause) {
      setError(refusalText(cause));
      setBusy(false);
    }
  };
  return { busy, error, send };
}

const blank = (q: AskQuestion): AskAnswer => ({ id: q.id, pick: [], text: "" });
const answered = (a: AskAnswer) => a.pick.length > 0 || a.text.trim() !== "";

function QuestionCard({ ask, staff, onAnswer, testId }: { ask: RunAsk; staff: boolean; onAnswer: Answer; testId: string }) {
  const { t, i18n } = useTranslation();
  const [answers, setAnswers] = useState<AskAnswer[]>(() => ask.questions.map(blank));
  const { busy, error, send } = useSend(onAnswer, ask);
  const set = (i: number, next: Partial<AskAnswer>) => setAnswers((all) => all.map((a, j) => (j === i ? { ...a, ...next } : a)));
  const ready = answers.every(answered);
  const until = ask.expires_at === null ? "" : new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(ask.expires_at));
  return (
    <CardFrame title={t("setup.asks.questionTitle")} testId={testId}>
      <Stack sx={{ gap: 2 }}>
        {ask.questions.map((q, i) => (
          <Box key={q.id} data-testid={`${testId}-${q.id}`}>
            {q.header !== "" && <Typography variant="overline" dir="auto" sx={{ color: "text.secondary" }}>{q.header}</Typography>}
            {q.multi ? (
              <Box role="group" aria-label={q.question}>
                <Typography variant="body2" dir="auto" sx={{ fontWeight: 600, mb: 0.5 }}>{q.question}</Typography>
                {q.options.map((o, k) => (
                  <CheckboxField
                    key={o.label}
                    label={<OptionLabel label={o.label} description={o.description} />}
                    checked={answers[i].pick.includes(o.label)}
                    onChange={(on) => set(i, { pick: on ? [...answers[i].pick, o.label] : answers[i].pick.filter((p) => p !== o.label) })}
                    disabled={!staff || busy}
                    testId={`${testId}-${q.id}-opt-${k}`}
                  />
                ))}
              </Box>
            ) : (
              <RadioGroupField
                label={<Typography component="span" variant="body2" dir="auto" sx={{ fontWeight: 600 }}>{q.question}</Typography>}
                options={q.options.map((o) => ({ value: o.label, label: <OptionLabel label={o.label} description={o.description} /> }))}
                value={answers[i].pick[0] ?? ""}
                onChange={(v) => set(i, { pick: [v] })}
                disabled={!staff || busy}
                testId={`${testId}-${q.id}-choice`}
              />
            )}
            {staff && (
              <TextInputField
                label={t("setup.asks.other")}
                value={answers[i].text}
                onChange={(text) => set(i, { text })}
                disabled={busy}
                dir="auto"
                testId={`${testId}-${q.id}-text`}
              />
            )}
          </Box>
        ))}
        {error !== null && (
          <InlineAlert severity="error" title={t("setup.asks.refused")} testId={`${testId}-refused`}>
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          {staff ? (
            <Button variant="contained" disabled={!ready || busy} onClick={() => void send({ answers })} data-testid={`${testId}-send`}>
              {t("setup.asks.send")}
            </Button>
          ) : (
            <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("setup.asks.readOnly")}</Typography>
          )}
          {until !== "" && <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.asks.until", { when: until })}</Typography>}
        </Stack>
      </Stack>
    </CardFrame>
  );
}

function OptionLabel({ label, description }: { label: string; description: string }) {
  return (
    <Box component="span" sx={{ display: "inline-flex", flexDirection: "column" }}>
      <Box component="span" dir="auto">{label}</Box>
      {description !== "" && (
        <Typography component="span" variant="caption" dir="auto" sx={{ color: "text.secondary" }}>{description}</Typography>
      )}
    </Box>
  );
}

function PermissionCard({ ask, staff, onAnswer, testId }: { ask: RunAsk; staff: boolean; onAnswer: Answer; testId: string }) {
  const { t } = useTranslation();
  const mono = useTheme().typography.fontFamilyMonospace;
  const [note, setNote] = useState("");
  // The rule "allow for this run / project" sets (JSW-38): the card's proposal, which the human can narrow.
  const [rule, setRule] = useState(ask.proposed_rule);
  const { busy, error, send } = useSend(onAnswer, ask);
  const ruled = ask.proposed_rule !== "";
  // Bash (the user's decision, 2026-11-28): Allow once, Allow for this run by the exact command, or Deny; its rule
  // can't be edited and there is no project rule (a prefix leaks: git, npm, sed, tar, rsync … run other commands).
  const bash = ask.tool_name === "Bash";
  return (
    <CardFrame title={t("setup.asks.permissionTitle", { tool: ask.tool_name })} testId={testId}>
      <Typography variant="body2" sx={{ mb: 1 }}>{t(bash ? "setup.asks.bashIntro" : "setup.asks.permissionIntro")}</Typography>
      <Box
        component="pre"
        dir="ltr"
        aria-label={t("setup.asks.input")}
        data-testid={`${testId}-input`}
        sx={{ m: 0, mb: 1.5, p: 1, bgcolor: "background.sunken", borderRadius: 1, fontFamily: mono, fontSize: "caption.fontSize", whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 240, overflowY: "auto" }}
      >
        {JSON.stringify(ask.input, null, 2)}
      </Box>
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.asks.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {staff ? (
        <Stack sx={{ gap: 1.5 }}>
          <TextInputField label={t("setup.asks.note")} value={note} onChange={setNote} disabled={busy} dir="auto" testId={`${testId}-note`} />
          {ruled && !bash && (
            <TextInputField
              label={t("setup.asks.rule")}
              helperText={t("setup.asks.ruleHelp")}
              value={rule}
              onChange={setRule}
              disabled={busy}
              dir="ltr"
              monospace
              testId={`${testId}-rule`}
            />
          )}
          {ruled && ask.proposed_rule_runs_code && (
            <Typography variant="body2" sx={{ color: "warning.main" }} data-testid={`${testId}-runs-code`}>
              {t("setup.asks.runsCode")}
            </Typography>
          )}
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
            <Button variant="contained" disabled={busy} onClick={() => void send({ allow: true, note })} data-testid={`${testId}-allow`}>
              {t("setup.asks.allow")}
            </Button>
            {ruled && (
              <Button variant="outlined" disabled={busy || rule.trim() === ""} onClick={() => void send(bash ? { allow: true, note, scope: "run" } : { allow: true, note, scope: "run", rule })} data-testid={`${testId}-allow-run`}>
                {t("setup.asks.allowRun")}
              </Button>
            )}
            {ruled && !bash && (
              <Button variant="outlined" disabled={busy || rule.trim() === ""} onClick={() => void send({ allow: true, note, scope: "project", rule })} data-testid={`${testId}-allow-project`}>
                {t("setup.asks.allowProject")}
              </Button>
            )}
            <Button variant="outlined" color="error" disabled={busy} onClick={() => void send({ allow: false, note })} data-testid={`${testId}-deny`}>
              {t("setup.asks.deny")}
            </Button>
          </Stack>
        </Stack>
      ) : (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("setup.asks.readOnly")}</Typography>
      )}
    </CardFrame>
  );
}

/** A decided ask in a word or a list: drawn in the step's list, or under its tool call in the transcript. */
export function Decided({ ask, testId }: { ask: RunAsk; testId: string }) {
  const { t, i18n } = useTranslation();
  // `human:<user>` on the human's card; an agent's answer is its own name, `manager-2 for admin` (JSW-41).
  const who = ask.decided_by.startsWith("human:") ? ask.decided_by.slice("human:".length) : ask.decided_by;
  const when = (v: string | null) => (v === null ? "" : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)));
  let what: string;
  if (ask.status === "expired") {
    what = t(ask.kind === "question" ? "setup.asks.expiredQuestion" : "setup.asks.expiredPermission", { why: ask.decided_by });
  } else if (ask.kind === "permission" && ask.allowed_by !== null) {
    // No card: a rule a human set allowed it (JSW-38), or the app's own (`own`: core/own_output.py, a job's jsw). Say which,
    // and who set it when, so the human sees what ran.
    const by = ask.allowed_by;
    what = t(by.source === "own" ? `setup.asks.allowedByRule.own.${by.rule}` : `setup.asks.allowedByRule.${by.source}`,
      { tool: ask.tool_name, rule: by.rule, who: by.set_by, when: when(by.set_at) });
  } else if (ask.kind === "permission") {
    what = t(ask.status === "allowed" ? "setup.asks.allowedBy" : "setup.asks.deniedBy", { tool: ask.tool_name, who })
      + (ask.scope !== "" ? ` · ${t(`setup.asks.scoped.${ask.scope}`, { rule: ask.rule })}` : "")
      + (ask.note !== "" ? ` · ${ask.note}` : "");
  } else {
    // One line per question, named by its short header (the card showed the full text).
    const lines = ask.reply !== ""
      ? [{ key: "reply", name: "", value: ask.reply }]
      : ask.answers.map((a) => {
          const q = ask.questions.find((x) => x.id === a.id);
          return { key: a.id, name: q?.header || q?.question || a.id, value: [...a.pick, ...(a.text !== "" ? [a.text] : [])].join(", ") };
        });
    return (
      <Typography component="li" variant="body2" data-testid={`${testId}-decided`} data-status={ask.status}>
        {t("setup.asks.answeredBy", { who })}
        <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
          {lines.map((l) => (
            // The item is the page's, its bullet inside the card; the words in it are their own direction's.
            <Box component="li" key={l.key}>
              <bdi>
                {l.name !== "" && <Box component="span" sx={{ fontWeight: 600 }}>{l.name}: </Box>}
                {l.value}
              </bdi>
            </Box>
          ))}
        </Box>
      </Typography>
    );
  }
  return (
    <Typography component="li" variant="body2" data-testid={`${testId}-decided`} data-status={ask.status}>
      <bdi>{what}</bdi>
    </Typography>
  );
}
