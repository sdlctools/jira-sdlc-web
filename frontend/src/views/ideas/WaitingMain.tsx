import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { answerIdeaQuestion, listWaitingQuestions, type WaitingQuestion } from "../../api/ideas";
import { listJobsIn } from "../../api/jobs";
import { listWaitingMachineJobs } from "../../api/machineJobs";
import { jobPath } from "../jobs/jobFormat";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { allowPath, useLoginRequests } from "../auth/useLoginRequests";
import IdeaQuestionCard from "../shared/IdeaQuestionCard";
import { IDEA_STATE, ideaPath } from "../shared/ideaFormat";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

type Group = { key: string; idea: WaitingQuestion["idea"]; project: WaitingQuestion["project"]; questions: WaitingQuestion[] };

/** The questions by idea, in the server's order (newest idea first, then by number). */
const byIdea = (questions: WaitingQuestion[]): Group[] => {
  const groups = new Map<string, Group>();
  for (const q of questions) {
    const key = `${q.project.slug}:${q.idea.id}`;
    const group = groups.get(key) ?? { key, idea: q.idea, project: q.project, questions: [] };
    group.questions.push(q);
    groups.set(key, group);
  }
  return [...groups.values()];
};

/**
 * **Waiting on you** (JSW-53, `/waiting`): every open question on an idea, across every project, newest idea first,
 * each answerable here (an answer keeps the user's words, who and when). Live: any `idea.*` event reads it again, as it
 * does the sidebar's count. Above them, the jobs whose plan card waits for the user (JSW-62), each linking to it; the
 * page says nothing waits only when none does. And the jobs of version 2 whose card waits: they have no page yet, so each
 * says the command that shows its card. First of all, the sessions asking to sign in (backlog item 49), each linking to
 * its own page, where it is allowed or denied.
 */
export default function WaitingMain() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => listWaitingQuestions(), `waiting:${version}`);
  const [kept, setKept] = useState<WaitingQuestion[] | null>(null);
  if (loaded.data !== undefined && kept !== loaded.data.questions) setKept(loaded.data.questions);
  const reload = () => setVersion((v) => v + 1);
  useEventRefresh(ofFamilies(["idea."]), reload);
  const [jobsVersion, setJobsVersion] = useState(0);
  const plans = useLoad(() => listJobsIn(["plan_ready"]), `waiting-jobs:${jobsVersion}`);
  useEventRefresh(ofFamilies(["job."]), () => setJobsVersion((v) => v + 1));
  const [cardsVersion, setCardsVersion] = useState(0);
  const cards = useLoad(() => listWaitingMachineJobs(), `waiting-cards:${cardsVersion}`);
  useEventRefresh(ofFamilies(["machine_job.", "machine_card."]), () => setCardsVersion((v) => v + 1));
  const questions = loaded.data?.questions ?? kept;
  const plansWaiting = (plans.data?.jobs.length ?? 0) > 0;
  const asking = useLoginRequests() ?? [];
  const cardsWaiting = (cards.data?.jobs.length ?? 0) > 0;

  return (
    <Stack sx={{ gap: 2 }}>
      <ScreenHeader title={t("pages.waiting")} subtitle={t("waiting.intro")} />
      <SignInHint text={t("waiting.signIn")} testId="waiting-sign-in-hint" />
      {asking.length > 0 && (
        <Stack component="section" aria-labelledby="waiting-sign-ins" sx={{ gap: 1 }} data-testid="waiting-sign-ins">
          <Typography variant="h6" component="h2" id="waiting-sign-ins">{t("loginRequest.waiting.heading")}</Typography>
          {asking.map((r) => (
            <Stack key={r.id} direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Link component={RouterLink} to={allowPath(r.id)} data-testid={`waiting-sign-in-${r.id}`}>
                {r.label === "" ? t("loginRequest.waiting.unnamed") : t("loginRequest.waiting.named", { label: r.label })}
              </Link>
              <Typography variant="body2" sx={{ color: "text.secondary" }}>
                {t("loginRequest.checkCode")}: <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{r.check}</Box>
              </Typography>
            </Stack>
          ))}
        </Stack>
      )}
      {plansWaiting && (
        <Stack component="section" aria-labelledby="waiting-plans" sx={{ gap: 1 }} data-testid="waiting-plans">
          <Typography variant="h6" component="h2" id="waiting-plans">{t("jobs.waiting.heading")}</Typography>
          {plans.data!.jobs.map((job) => (
            <Stack key={job.id} direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Link component={RouterLink} to={jobPath(job.project, job.id)} aria-label={t("jobs.waiting.open", { title: job.title })} data-testid={`waiting-plan-${job.id}`}>
                <span dir="auto">{job.title}</span>
              </Link>
              <StateBadge state="waiting" label={t("jobs.states.plan_ready")} size="small" testId={`waiting-plan-${job.id}-state`} />
              <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }}>{job.project_name}</Typography>
            </Stack>
          ))}
        </Stack>
      )}
      {cardsWaiting && (
        <Stack component="section" aria-labelledby="waiting-cards" sx={{ gap: 1 }} data-testid="waiting-cards">
          <Typography variant="h6" component="h2" id="waiting-cards">{t("waiting.cards.heading")}</Typography>
          {cards.data!.jobs.map((job) => (
            <Stack key={job.id} direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`waiting-card-${job.id}`}>
              <Typography variant="body1" dir="auto">{job.topic || job.machine}</Typography>
              <StateBadge state="waiting" label={job.card?.title ?? job.at} size="small" testId={`waiting-card-${job.id}-state`} />
              <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }}>{job.project_name}</Typography>
              <Typography variant="body2" sx={{ color: "text.secondary" }}>
                {t("waiting.cards.how")} <code dir="ltr">{`jsw machine show ${job.id}`}</code>
              </Typography>
            </Stack>
          ))}
        </Stack>
      )}
      {loaded.error !== undefined && <InlineAlert severity="error" testId="waiting-error">{t("waiting.error")}</InlineAlert>}
      {questions === null
        ? loaded.error === undefined && <LoadingLine testId="waiting-loading">{t("waiting.loading")}</LoadingLine>
        : questions.length === 0
          ? !plansWaiting && !cardsWaiting && asking.length === 0 && <EmptyState testId="waiting-empty">{t("waiting.empty")}</EmptyState>
          : (
            <Stack sx={{ gap: 3 }} data-testid="waiting-list">
              {byIdea(questions).map((group) => (
                <Stack component="section" key={group.key} aria-labelledby={`waiting-idea-${group.key}`} sx={{ gap: 1.5 }} data-testid={`waiting-idea-${group.idea.id}`}>
                  <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
                    <Typography variant="h6" component="h2" id={`waiting-idea-${group.key}`}>
                      <Link component={RouterLink} to={ideaPath(group.project.slug, group.idea.id)} data-testid={`waiting-idea-${group.idea.id}-link`}>
                        <span dir="auto">{group.idea.title}</span>
                      </Link>
                    </Typography>
                    <StateBadge state={IDEA_STATE[group.idea.status]} label={t(`ideas.status.${group.idea.status}`)} size="small" testId={`waiting-idea-${group.idea.id}-status`} />
                    <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }}>{group.project.name}</Typography>
                  </Stack>
                  {group.questions.map((q) => (
                    <IdeaQuestionCard
                      key={q.id}
                      question={q}
                      staff={staff}
                      onAnswer={(answer) => answerIdeaQuestion(group.project.slug, group.idea.id, q.number, answer).then(reload)}
                      testId={`waiting-question-${q.id}`}
                    />
                  ))}
                </Stack>
              ))}
            </Stack>
          )}
    </Stack>
  );
}
