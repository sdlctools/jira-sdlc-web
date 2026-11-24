import { StateBadge } from "../../../design-system/components/feedback";
import { jiraState } from "../../../lib/workspace/jiraStatus";

export type IssueStatusChipProps = {
  /** The Jira status as the board names it ("In Review"): shown as written. */
  status: string;
  testId: string;
};

/** **A Jira issue's status** as a `StateBadge`: the board's own words, coloured by `jiraState` (the one mapping). */
function IssueStatusChip({ status, testId }: IssueStatusChipProps) {
  return <StateBadge state={jiraState(status)} label={status} size="small" testId={testId} />;
}

export default IssueStatusChip;
