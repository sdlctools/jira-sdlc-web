import { useEffect, useState } from "react";
import { Link as RouterLink, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import { getSetup, type Setup, type StatusCheck } from "../../api/setup";
import { visuallyHidden } from "../../design-system/components/a11y";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { PanelTabs, tabPanelProps } from "../../design-system/components/tabs";
import { useIsStaff } from "../auth/AuthProvider";
import MergePolicyPanel from "../shared/MergePolicyPanel";
import StoryQaPanel from "./StoryQaPanel";
import QaPolicyPanel from "../shared/QaPolicyPanel";
import ResolveGrantPanel from "../shared/ResolveGrantPanel";
import RunLimitsPanel from "../shared/RunLimitsPanel";
import ToolRulesPanel from "../shared/ToolRulesPanel";
import { useLoad } from "../shared/useLoad";
import SecretsForm from "./SecretsForm";
import SetupChecklist from "./SetupChecklist";
import SetupRunsPanel from "./SetupRunsPanel";
import StationTeamLine from "./StationTeamLine";
import { SETUP_SECTIONS, sectionBadges, setupPath, trialReady, type SectionBadge, type SetupSection } from "./setupSections";
import TeamConfigForm from "./TeamConfigForm";
import WorkflowTrialPanel from "./WorkflowTrialPanel";

/**
 * **A project's Setup tab** (docs/architecture.md §8, slice 1), one section per segment of
 * `/projects/:slug/setup/:section` (JSW-49): the checklist, which is the plugin's statuscheck; the config and
 * credentials, the two `.jst/` files it checks — the team config (written directly, as `jst-install` does, the base
 * branch in it) and the secrets (write-only); the stack — the workflow trial, then the survey and stack skills run
 * headless (docs/onboarding.md §6.1); the workers — the station's default team its runs' profiles come from (JSW-61) and the
 * tools they may use (JSW-38); merging — the project's grant for the merge-conflict question (JSW-33) and its merge
 * setting (JSW-44). Reading needs no session; every write needs a staff one.
 */
export default function SetupTab({ slug, section }: { slug: string; section: SetupSection }) {
  const { t } = useTranslation();
  const staff = useIsStaff();
  // Bumped when the credentials' source changes (JSW-37): the team file and the local file both moved.
  const [version, setVersion] = useState(0);
  // One load for every section: moving between them reads nothing again.
  const loaded = useLoad(() => getSetup(slug), `setup:${slug}:${version}`);
  if (loaded.loading) return <LoadingLine testId="setup-loading">{t("setup.loading")}</LoadingLine>;
  const setup = loaded.data;
  if (setup === undefined) return <InlineAlert severity="error" testId="setup-error">{t("setup.error")}</InlineAlert>;
  // An instance writes no project's checkout but its own (JSW-29): the steps read as they do without staff, the profiles
  // (the app's own rows) stay editable.
  return (
    <SetupBody
      slug={slug}
      section={section}
      setup={setup}
      staff={staff && setup.read_only === ""}
      profilesStaff={staff}
      onReload={() => setVersion((v) => v + 1)}
    />
  );
}

type BodyProps = { slug: string; section: SetupSection; setup: Setup; staff: boolean; profilesStaff: boolean; onReload: () => void };

function SetupBody({ slug, section, setup, staff, profilesStaff, onReload }: BodyProps) {
  const { t } = useTranslation();
  const { hash, key: navigation } = useLocation();
  // The saved team config, as the form last wrote it: the trial and the badges follow it without a reload.
  const [team, setTeam] = useState(setup.team_config);
  // The local file's keys, as the secrets form last wrote them: the config's badge follows them.
  const [secrets, setSecrets] = useState(setup.secrets);
  // The latest check, as the checklist follows it: the stack steps show its rows about the stack, the tabs its failures.
  const [check, setCheck] = useState<StatusCheck | null>(setup.check);
  const source = check?.credentials ?? setup.credentials ?? null;
  const badges = sectionBadges({ check, team, secrets, source, checkoutPresent: setup.checkout_present });

  // A failing row's link names the block that fixes it (`#setup-secrets-block`): brought into view, and focus moved to it.
  // On every navigation to it, not only a new address: following the same link again brings the form back too.
  useEffect(() => {
    if (hash === "") return;
    const block = document.getElementById(decodeURIComponent(hash.slice(1)));
    block?.focus({ preventScroll: true });
    block?.scrollIntoView?.({ block: "start" });
  }, [navigation, hash]);

  // Every section stays mounted, the others hidden: a half-edited form and each panel's live refreshes outlive a move.
  const panel = (id: SetupSection) => ({
    ...tabPanelProps("setup", id),
    hidden: section !== id,
    "data-testid": `setup-panel-${id}`,
    sx: { display: section === id ? "flex" : "none", flexDirection: "column", gap: 3 },
  });

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 3, maxWidth: 1100 }}>
      {!staff && setup.read_only === "" && <InlineAlert severity="info" testId="setup-read-only">{t("setup.readOnly")}</InlineAlert>}
      {setup.read_only !== "" && (
        <InlineAlert severity="info" testId="setup-instance-copy">
          <span title={setup.read_only}>{t("setup.instanceCopy")}</span>
        </InlineAlert>
      )}
      {setup.plugin_problem !== null && (
        <InlineAlert severity="error" title={t("setup.pluginProblem")} testId="setup-plugin-problem">
          <span dir="auto">{setup.plugin_problem}</span>
        </InlineAlert>
      )}
      <PanelTabs
        tabs={SETUP_SECTIONS.map((id) => ({
          id,
          label: <SectionLabel text={t(`setup.tabs.${id}`)} badge={badges[id]} testId={`setup-tabs-badge-${id}`} />,
          link: { component: RouterLink, to: setupPath(slug, id) },
        }))}
        value={section}
        fullWidth={false}
        ariaLabel={t("setup.tabs.label")}
        idPrefix="setup"
        testId="setup-tabs"
      />
      <Box {...panel("checklist")}>
        <SetupChecklist slug={slug} initial={setup.check} staff={staff} canRun={setup.plugin_problem === null} onChange={setCheck} />
      </Box>
      <Box {...panel("config")}>
        {!setup.checkout_present || setup.team_config === null || setup.secrets === null ? (
          <InlineAlert severity="error" testId="setup-no-checkout">{t("setup.noCheckout")}</InlineAlert>
        ) : (
          <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" }, alignItems: "start" }}>
            <Box id="setup-team-block" tabIndex={-1} sx={{ outline: "none" }}>
              <TeamConfigForm slug={slug} initial={setup.team_config} branchAction={setup.actions.base_branch} staff={staff} onSaved={setTeam} />
            </Box>
            <Box id="setup-secrets-block" tabIndex={-1} sx={{ outline: "none" }}>
              <SecretsForm
                slug={slug}
                initial={setup.secrets}
                staff={staff}
                named={team?.values.JST_CREDENTIALS ?? ""}
                source={source}
                offers={setup.credential_offers ?? []}
                onSource={onReload}
                onSaved={setSecrets}
              />
            </Box>
          </Box>
        )}
      </Box>
      <Box {...panel("stack")}>
        {setup.checkout_present ? (
          <>
            <WorkflowTrialPanel
              slug={slug}
              initial={setup.actions.workflow_trial}
              staff={staff}
              ready={trialReady(team)}
              projectKey={team?.values.PROJECT_KEY ?? ""}
            />
            <Box id="setup-runs-block" tabIndex={-1} sx={{ outline: "none" }}>
              <SetupRunsPanel slug={slug} initial={setup.runs} staff={staff} check={check} />
            </Box>
          </>
        ) : (
          <InlineAlert severity="error" testId="setup-stack-no-checkout">{t("setup.noCheckout")}</InlineAlert>
        )}
      </Box>
      <Box {...panel("workers")}>
        {/* What its runs run with: their request's team, else the station's default team (JSW-61), read only here. */}
        <StationTeamLine testId="setup-workers-team" />
        {/* The tools its runs may use without asking, beyond the fixed ones (JSW-38): the app's own rows, as the grants. */}
        <ToolRulesPanel slug={slug} staff={profilesStaff} testId="setup-tool-rules" />
        {/* How long its runs may take, per kind (JSW-114): the app's own rows, beside the tool rules. */}
        <RunLimitsPanel slug={slug} staff={profilesStaff} testId="setup-run-limits" />
      </Box>
      <Box {...panel("merging")}>
        {/* The project's standing answer to the merge-conflict question (JSW-33): the app's own rows, as the profiles. */}
        <ResolveGrantPanel slug={slug} staff={profilesStaff} testId="setup-grants" />
        {/* Who merges into the base (JSW-44): the merge grant, beside the merge-conflict one. */}
        <MergePolicyPanel slug={slug} staff={profilesStaff} testId="setup-merge-policy" />
        {/* Whether QA runs after the executor, and whether the reviewer waits for it (JSW-51): the qa grant, beside it. */}
        <QaPolicyPanel slug={slug} staff={profilesStaff} testId="setup-qa-policy" />
        {/* A story's QA (JSW-92): the team file's keys the plugin's story machine reads, beside the issue's QA setting. */}
        <StoryQaPanel slug={slug} staff={profilesStaff} testId="setup-story-qa" />
      </Box>
    </Box>
  );
}

const PILL = {
  minWidth: 20, height: 20, px: 0.75, borderRadius: 10, display: "inline-flex", alignItems: "center", justifyContent: "center",
  fontSize: "caption.fontSize", fontWeight: 700, lineHeight: 1,
} as const;

/**
 * A section's tab label and its badges, the two counts apart, so one cause is never added up twice (a template PAT is
 * a value not set and the failing gh_auth row): a red count of its failing checks, an amber count of its values not
 * set, or a dot while a step waits on another section. Their words are in the tab's name, not only their colours.
 */
function SectionLabel({ text, badge, testId }: { text: string; badge: SectionBadge; testId: string }) {
  const { t, i18n } = useTranslation();
  const waiting = badge.fails === 0 && badge.unset === 0 && badge.waiting;
  const parts = [
    ...(badge.fails > 0 ? [t("setup.tabs.fails", { count: badge.fails })] : []),
    ...(badge.unset > 0 ? [t("setup.tabs.unset", { count: badge.unset })] : []),
    ...(waiting ? [t("setup.tabs.waiting")] : []),
  ];
  const said = new Intl.ListFormat(i18n.language, { type: "unit" }).format(parts);
  return (
    <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.75 }}>
      {text}
      {parts.length > 0 && (
        <Box component="span" aria-hidden title={said} data-testid={testId} sx={{ display: "inline-flex", alignItems: "center", gap: 0.5 }}>
          {badge.fails > 0 && (
            <Box component="span" data-testid={`${testId}-fails`} sx={{ ...PILL, bgcolor: "error.main", color: "error.contrastText" }}>{badge.fails}</Box>
          )}
          {badge.unset > 0 && (
            <Box component="span" data-testid={`${testId}-unset`} sx={{ ...PILL, bgcolor: "warning.main", color: "warning.contrastText" }}>{badge.unset}</Box>
          )}
          {waiting && <Box component="span" data-testid={`${testId}-waiting`} sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: "warning.main" }} />}
        </Box>
      )}
      {/* Its own box, so the tab's name keeps the space before it. */}
      {parts.length > 0 && <Box component="span" sx={{ ...visuallyHidden, display: "inline-block" }}>{said}</Box>}
    </Box>
  );
}
