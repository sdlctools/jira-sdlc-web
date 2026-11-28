import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import { getSetup, type Setup, type StatusCheck, type TeamConfig } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import MergePolicyPanel from "../shared/MergePolicyPanel";
import ResolveGrantPanel from "../shared/ResolveGrantPanel";
import ToolRulesPanel from "../shared/ToolRulesPanel";
import { useLoad } from "../shared/useLoad";
import RoleProfilesForm from "./RoleProfilesForm";
import SecretsForm from "./SecretsForm";
import SetupChecklist from "./SetupChecklist";
import SetupRunsPanel from "./SetupRunsPanel";
import TeamConfigForm from "./TeamConfigForm";
import WorkflowTrialPanel from "./WorkflowTrialPanel";

/**
 * **A project's Setup tab** (docs/architecture.md §8, slice 1): the checklist, which is the
 * plugin's statuscheck, then the two `.jst/` files it checks — the team config (written
 * directly, as `jst-install` does) and the secrets (write-only). Reading needs no session;
 * every write needs a staff one. Then the steps the app does once asked (the base branch sits in
 * the team config; the workflow trial below it), and the stack: the survey and stack skills run headless
 * (docs/onboarding.md §6.1). Last, the worker profile each role's runs get by default (JSW-20), and the project's grant
 * for the merge-conflict question (JSW-33).
 */
export default function SetupTab({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const staff = useIsStaff();
  // Bumped when the credentials' source changes (JSW-37): the team file and the local file both moved.
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getSetup(slug), `setup:${slug}:${version}`);
  if (loaded.loading) return <LoadingLine testId="setup-loading">{t("setup.loading")}</LoadingLine>;
  const setup = loaded.data;
  if (setup === undefined) return <InlineAlert severity="error" testId="setup-error">{t("setup.error")}</InlineAlert>;
  // An instance writes no project's checkout but its own (JSW-29): the steps read as they do without staff, the profiles
  // (the app's own rows) stay editable.
  return <SetupBody slug={slug} setup={setup} staff={staff && setup.read_only === ""} profilesStaff={staff} onReload={() => setVersion((v) => v + 1)} />;
}

/** Ready to try the workflow: the team file names the key and the four statuses. */
const trialReady = (team: TeamConfig | null) =>
  team !== null && team.exists && ["PROJECT_KEY", "STATUS_TODO", "STATUS_IN_PROGRESS", "STATUS_IN_REVIEW", "STATUS_DONE"]
    .every((k) => team.values[k as keyof TeamConfig["values"]] !== "");

function SetupBody({ slug, setup, staff, profilesStaff, onReload }: { slug: string; setup: Setup; staff: boolean; profilesStaff: boolean; onReload: () => void }) {
  const { t } = useTranslation();
  // The saved team config, as the form last wrote it: the trial follows it without a reload.
  const [team, setTeam] = useState(setup.team_config);
  // The latest check, as the checklist follows it: the stack steps show its rows about the stack.
  const [check, setCheck] = useState<StatusCheck | null>(setup.check);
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
      <SetupChecklist slug={slug} initial={setup.check} staff={staff} canRun={setup.plugin_problem === null} onChange={setCheck} />
      {!setup.checkout_present || setup.team_config === null || setup.secrets === null ? (
        <InlineAlert severity="error" testId="setup-no-checkout">{t("setup.noCheckout")}</InlineAlert>
      ) : (
        <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" }, alignItems: "start" }}>
          <TeamConfigForm slug={slug} initial={setup.team_config} branchAction={setup.actions.base_branch} staff={staff} onSaved={setTeam} />
          <SecretsForm
            slug={slug}
            initial={setup.secrets}
            staff={staff}
            named={team?.values.JST_CREDENTIALS ?? ""}
            source={check?.credentials ?? setup.credentials ?? null}
            offers={setup.credential_offers ?? []}
            onSource={onReload}
          />
        </Box>
      )}
      {setup.checkout_present && (
        <WorkflowTrialPanel
          slug={slug}
          initial={setup.actions.workflow_trial}
          staff={staff}
          ready={trialReady(team)}
          projectKey={team?.values.PROJECT_KEY ?? ""}
        />
      )}
      {setup.checkout_present && <SetupRunsPanel slug={slug} initial={setup.runs} staff={staff} check={check} />}
      {/* What every run of the project runs with, unless one is picked for it (JSW-20). */}
      <RoleProfilesForm slug={slug} staff={profilesStaff} />
      {/* The project's standing answer to the merge-conflict question (JSW-33): the app's own rows, as the profiles. */}
      <ResolveGrantPanel slug={slug} staff={profilesStaff} testId="setup-grants" />
      {/* Who merges into the base (JSW-44): the merge grant, beside the merge-conflict one. */}
      <MergePolicyPanel slug={slug} staff={profilesStaff} testId="setup-merge-policy" />
      {/* The tools its runs may use without asking, beyond the fixed ones (JSW-38): the app's own rows, as the grants. */}
      <ToolRulesPanel slug={slug} staff={profilesStaff} testId="setup-tool-rules" />
    </Box>
  );
}
