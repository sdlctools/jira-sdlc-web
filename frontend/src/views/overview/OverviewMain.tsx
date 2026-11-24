import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Chip from "@mui/material/Chip";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import { listIssues, listProjects, getOverview } from "../../api/workspace";
import { TrendTile } from "../../blocks/charts";
import { IssuesTable } from "../../blocks/tables";
import { ShareBars, StackedChart } from "../../design-system/components/charts";
import { InlineAlert } from "../../design-system/components/feedback";
import { SwitchField } from "../../design-system/components/forms";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { compactNumber, fullNumber } from "../../lib/workspace/format";
import { isDone } from "../../lib/workspace/jiraStatus";
import { projectSlots } from "../../lib/workspace/projectSlots";
import { issueRows } from "../shared/issueRows";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";

const PREVIEW_ROWS = 10;

/** `/` — the workspace dashboard: every project's history, issues and conversations as one picture. */
export default function OverviewMain() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [hideDone, setHideDone] = useState(false);
  const loaded = useLoad(() => Promise.all([getOverview(), listProjects(), listIssues()]), "overview");

  if (loaded.loading) return <LoadingLine testId="overview-loading">{t("overview.loading")}</LoadingLine>;
  if (loaded.error !== undefined || loaded.data === undefined) {
    return <InlineAlert severity="error" testId="overview-error">{t("overview.error")}</InlineAlert>;
  }
  const [overview, projects, issues] = loaded.data;
  if (overview.totals.projects === 0) return <EmptyState testId="overview-empty">{t("overview.empty")}</EmptyState>;

  const slot = projectSlots(projects.map((p) => p.slug));
  const window = overview.window;
  const sparklineLabel = (label: string) => (window === null ? label : t("overview.sparkline", { label, from: window.from, to: window.to }));
  const caption = window === null ? undefined : t("overview.window", { from: window.from, to: window.to });
  const tiles = [
    { id: "commits", value: overview.totals.commits, trend: overview.trends.commits, riseIsGood: true },
    { id: "issues", value: overview.totals.issues, trend: overview.trends.issues, riseIsGood: true },
    { id: "conversations", value: overview.totals.conversations, trend: overview.trends.conversations, riseIsGood: true },
    { id: "tokens", value: overview.totals.tokens, trend: overview.trends.tokens, riseIsGood: false },
  ] as const;
  const preview = issueRows(issues.results.filter((i) => !hideDone || !isDone(i.status)), projects).slice(0, PREVIEW_ROWS);
  const releaseMarkers = overview.commits_by_day.releases.flatMap((r) =>
    r.tags.map((tag) => ({ index: overview.commits_by_day.days.indexOf(r.day), title: `${tag.tag} · ${tag.project_name}` })),
  );

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <Box>
        <Typography variant="overline" sx={{ color: "primary.main", fontWeight: 700 }}>
          {t("overview.eyebrow")}
        </Typography>
        <ScreenHeader
          title={t("pages.overview")}
          subtitle={t("overview.intro")}
          actions={<Chip size="small" variant="outlined" label={t("overview.projectsChip", { count: overview.totals.projects })} data-testid="overview-projects" />}
        />
      </Box>

      <Grid container spacing={2}>
        {tiles.map((tile) => (
          <Grid key={tile.id} size={{ xs: 12, sm: 6, lg: 3 }}>
            <TrendTile
              label={t(`overview.tiles.${tile.id}`)}
              value={tile.value === null ? null : fullNumber(tile.value, lang)}
              notMeasuredLabel={t("overview.notCollected")}
              changePct={tile.trend.change_pct}
              riseIsGood={tile.riseIsGood}
              values={tile.trend.values}
              sparklineLabel={sparklineLabel(t(`overview.tiles.${tile.id}`))}
              caption={caption}
              testId={`overview-tile-${tile.id}`}
            />
          </Grid>
        ))}
      </Grid>

      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card variant="outlined" sx={{ p: 2, height: "100%" }} data-testid="overview-tokens">
            <Typography variant="h6" component="h2">{t("overview.tokensTitle")}</Typography>
            {overview.totals.tokens !== null && (
              <Typography variant="h4" component="p" sx={{ fontWeight: 800 }} dir="ltr">
                {compactNumber(overview.totals.tokens, lang)}
              </Typography>
            )}
            <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("overview.tokensSubtitle")}</Typography>
            <Box sx={{ mt: 2 }}>
              <StackedChart
                axis={overview.tokens_by_day.days}
                series={overview.tokens_by_day.series.map((s) => ({ id: s.id, label: s.label, values: s.values, slot: slot(s.id) ?? 0 }))}
                label={t("overview.tokensTitle")}
                formatValue={(v) => compactNumber(v, lang)}
                height={260}
                testId="overview-tokens-chart"
              />
            </Box>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card variant="outlined" sx={{ p: 2, height: "100%", display: "flex", flexDirection: "column", gap: 1 }} data-testid="overview-latest">
            <Box sx={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 1 }}>
              <Box>
                <Typography variant="h6" component="h2">{t("overview.latestIssues")}</Typography>
                <Typography variant="caption" sx={{ color: "text.secondary" }}>
                  {t("overview.latestIssuesSubtitle", { count: issues.count })}
                </Typography>
              </Box>
              <Box sx={{ display: "flex", flexDirection: "column", alignItems: "flex-end" }}>
                <Button component={RouterLink} to="/issues" size="small" data-testid="overview-all-issues">{t("overview.allIssues")}</Button>
                <SwitchField label={t("overview.hideDone")} checked={hideDone} onChange={setHideDone} size="small" testId="overview-hide-done" />
              </Box>
            </Box>
            <IssuesTable rows={preview} paged={false} ariaLabel={t("overview.latestIssues")} testId="overview-issues" />
          </Card>
        </Grid>
      </Grid>

      <Card variant="outlined" sx={{ p: 2 }} data-testid="overview-commits">
        <Typography variant="h6" component="h2">{t("overview.commitsTitle")}</Typography>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("overview.commitsSubtitle")}</Typography>
        <Box sx={{ mt: 2 }}>
          <StackedChart
            axis={overview.commits_by_day.days}
            series={overview.commits_by_day.series.map((s) => ({ id: s.id, label: s.label, values: s.values, slot: slot(s.id) ?? 0 }))}
            variant="bars"
            markers={releaseMarkers}
            label={t("overview.commitsTitle")}
            height={140}
            testId="overview-commits-chart"
          />
        </Box>
      </Card>

      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card variant="outlined" sx={{ p: 2, height: "100%" }}>
            <Typography variant="h6" component="h2" sx={{ mb: 1.5 }}>{t("overview.issuesByProject")}</Typography>
            <ShareBars
              label={t("overview.issuesByProject")}
              items={overview.issues_by_project.shares.map((s) => ({ ...s, slot: slot(s.id) }))}
              formatValue={(v) => fullNumber(v, lang)}
              testId="overview-by-project"
            />
          </Card>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card variant="outlined" sx={{ p: 2, height: "100%" }}>
            <Typography variant="h6" component="h2" sx={{ mb: 1.5 }}>{t("overview.issuesByStatus")}</Typography>
            <ShareBars
              label={t("overview.issuesByStatus")}
              items={overview.issues_by_status.shares}
              formatValue={(v) => fullNumber(v, lang)}
              testId="overview-by-status"
            />
          </Card>
        </Grid>
      </Grid>
    </Box>
  );
}
