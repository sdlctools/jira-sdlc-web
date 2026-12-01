import type { ComponentType } from "react";
import type { SvgIconProps } from "@mui/material/SvgIcon";
import BoltRoundedIcon from "@mui/icons-material/BoltRounded";
import BookmarkRoundedIcon from "@mui/icons-material/BookmarkRounded";
import BugReportRoundedIcon from "@mui/icons-material/BugReportRounded";
import CheckBoxRoundedIcon from "@mui/icons-material/CheckBoxRounded";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import TaskAltRoundedIcon from "@mui/icons-material/TaskAltRounded";

export type IssueTypeIconProps = {
  /** The Jira issue type as the board names it ("Epic", "Story", "Sub-task"). */
  type: string;
  testId: string;
};

type Look = { Icon: ComponentType<SvgIconProps>; color: SvgIconProps["color"]; look: string };

/** A type's icon and palette colour, read from its words (boards name them freely: "Subtask", "Sub-task"). */
function issueTypeLook(type: string): Look {
  const t = type.toLowerCase().replace(/[\s_-]/g, "");
  if (t === "epic") return { Icon: BoltRoundedIcon, color: "secondary", look: "epic" };
  if (t === "story") return { Icon: BookmarkRoundedIcon, color: "success", look: "story" };
  if (t === "bug") return { Icon: BugReportRoundedIcon, color: "error", look: "bug" };
  if (t === "subtask") return { Icon: TaskAltRoundedIcon, color: "info", look: "subtask" };
  if (t === "task") return { Icon: CheckBoxRoundedIcon, color: "primary", look: "task" };
  return { Icon: DescriptionOutlinedIcon, color: "action", look: "other" };
}

/**
 * **A Jira issue type as an icon**, as Jira marks it in a list: an Epic's bolt, a Story's bookmark, a Task's tick, a
 * Bug, a Sub-task; any other type a page. Decorative (`aria-hidden`): the type's words are always beside it or in
 * its own column.
 */
function IssueTypeIcon({ type, testId }: IssueTypeIconProps) {
  const { Icon, color, look } = issueTypeLook(type);
  return <Icon fontSize="small" color={color} aria-hidden="true" data-testid={testId} data-look={look} sx={{ flexShrink: 0 }} />;
}

export default IssueTypeIcon;
