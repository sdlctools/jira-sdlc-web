import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import { useTheme } from "@mui/material/styles";

import { usePageTitle } from "../main/pageTitle";
import ScreenHeader from "../shared/ScreenHeader";
import IssueReviewPanel from "./IssueReviewPanel";

/**
 * `/projects/:slug/issues/:key` — **review an issue an assigner run created** (JSW-17): `IssueReviewPanel` under the
 * issue's key, summary and Jira link, with a way back to the project's instances. The issue view's Description tab
 * shows the same panel (JSW-23).
 */
export default function IssueReviewMain() {
  const { t } = useTranslation();
  const theme = useTheme();
  const { slug = "", key = "" } = useParams();
  usePageTitle(key || undefined);

  // The arrow points back: left in English, right in Hebrew.
  const BackIcon = <ArrowBackRoundedIcon sx={{ transform: theme.direction === "rtl" ? "scaleX(-1)" : undefined }} />;
  const back = (
    <Button component={RouterLink} to={`/projects/${slug}/instances`} startIcon={BackIcon} data-testid="issue-review-back">
      {t("issueReview.back")}
    </Button>
  );

  return (
    <IssueReviewPanel
      key={`${slug}:${key}`}
      slug={slug}
      issueKey={key}
      before={back}
      header={(issue) => (
        <>
          <ScreenHeader
            title={issue.key}
            subtitle={<span dir="auto" data-testid="issue-review-summary">{issue.summary}</span>}
            actions={
              issue.url !== "" ? (
                <Button variant="outlined" href={issue.url} target="_blank" rel="noreferrer" endIcon={<OpenInNewRoundedIcon />} data-testid="issue-review-jira">
                  {t("issueReview.openInJira")}
                </Button>
              ) : undefined
            }
          />
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issue-review-facts">
            {t("issueReview.facts", { type: issue.type || "—", status: issue.status || "—" })}
          </Typography>
        </>
      )}
    />
  );
}
