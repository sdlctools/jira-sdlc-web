import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getProjectTimeline, TIMELINE_GROUPS, type TimelineGroup } from "../../api/timeline";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, FieldLabel, SelectField } from "../../design-system/components/forms";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { TablePager } from "../../design-system/components/tables";
import { TimelineList } from "../issues/Timeline";
import { useTimelineFeed } from "../issues/timelineFeed";

const PAGE_SIZES = [25, 50, 100] as const;

/**
 * **The project's timeline** (`/projects/:slug/timeline`, JSW-48): every recorded step of its issues, newest first,
 * filtered by issue, kind and station and paged by the server, live through the project's events.
 */
export default function ProjectTimelineTab({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const [issue, setIssue] = useState("");
  const [kinds, setKinds] = useState<TimelineGroup[]>([]);
  const [station, setStation] = useState("");
  const [page, setPage] = useState(0);
  const [rows, setRows] = useState<number>(PAGE_SIZES[1]);
  const query = { issue, kinds, station, limit: rows, offset: page * rows };
  const feed = useTimelineFeed(
    () => getProjectTimeline(slug, query),
    `timeline:${slug}:${JSON.stringify(query)}`,
    (event) => event.project_slug === slug,
  );
  const refilter = (apply: () => void) => {
    apply();
    setPage(0);
  };
  const toggle = (group: TimelineGroup, on: boolean) =>
    refilter(() => setKinds((now) => TIMELINE_GROUPS.filter((g) => (g === group ? on : now.includes(g)))));

  if (feed.error !== undefined) return <InlineAlert severity="error" testId="project-timeline-error">{t("timeline.error")}</InlineAlert>;
  const data = feed.page;
  const filtered = issue !== "" || kinds.length > 0 || station !== "";
  return (
    <Stack sx={{ gap: 2 }} data-testid="project-timeline">
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("timeline.projectHint")}</Typography>
      <Stack direction={{ xs: "column", md: "row" }} sx={{ gap: 2, alignItems: { md: "flex-start" } }}>
        <Box sx={{ minWidth: 200 }}>
          <SelectField
            label={t("timeline.filters.issue")}
            value={issue}
            onChange={(value) => refilter(() => setIssue(value))}
            emptyOption={t("timeline.filters.anyIssue")}
            options={(data?.issues ?? []).map((key) => ({ value: key, label: key }))}
            optionDir="ltr"
            fullWidth
            testId="project-timeline-issue"
          />
        </Box>
        <Box sx={{ minWidth: 180 }}>
          <SelectField
            label={t("timeline.filters.station")}
            value={station}
            onChange={(value) => refilter(() => setStation(value))}
            emptyOption={t("timeline.filters.anyStation")}
            options={(data?.stations ?? []).map((s) => ({ value: s, label: s === "hub" ? t("timeline.onHub") : s }))}
            fullWidth
            testId="project-timeline-station"
          />
        </Box>
        <Box component="fieldset" sx={{ border: 0, m: 0, p: 0, minWidth: 0 }} data-testid="project-timeline-kinds">
          <FieldLabel component="legend">{t("timeline.filters.kinds")}</FieldLabel>
          <Box sx={{ display: "flex", flexWrap: "wrap", columnGap: 1 }}>
            {TIMELINE_GROUPS.map((group) => (
              <CheckboxField
                key={group}
                label={t(`timeline.group.${group}`)}
                checked={kinds.includes(group)}
                onChange={(on) => toggle(group, on)}
                size="small"
                testId={`project-timeline-kind-${group}`}
              />
            ))}
          </Box>
        </Box>
      </Stack>
      {data === undefined ? (
        <LoadingLine testId="project-timeline-loading">{t("timeline.loading")}</LoadingLine>
      ) : data.results.length === 0 ? (
        <EmptyState testId="project-timeline-empty">{t(filtered ? "timeline.emptyFiltered" : "timeline.empty")}</EmptyState>
      ) : (
        <TimelineList entries={data.results} showIssue slug={slug} testId="project-timeline-list" />
      )}
      {data !== undefined && data.count > 0 && (
        <TablePager
          count={data.count}
          page={page}
          rowsPerPage={rows}
          onPageChange={setPage}
          onRowsPerPageChange={(n) => refilter(() => setRows(n))}
          labelRowsPerPage={t("timeline.filters.rowsPerPage")}
          labelDisplayedRows={({ from, to, count }) => t("timeline.filters.displayed", { from, to, count })}
          pageSizes={PAGE_SIZES}
          testId="project-timeline-pager"
        />
      )}
    </Stack>
  );
}
