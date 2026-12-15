import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import MarkdownText from "./MarkdownText";

const REQUIREMENTS = `# Conversations: per-assistant usage records

Every assistant conversation becomes a **database record** that knows how its own assistant reports usage.

## Decisions

1. **A concrete parent table**, not an abstract base.
2. **Manager sessions are included**.

| Field | Meaning |
|---|---|
| \`input_tokens\` | uncached input |
| \`output_tokens\` | output, thinking included |

- [x] Parsers for Claude and Muse
- [ ] Final QA

\`\`\`bash
cf usage --project CFR-1 --by role
\`\`\`
`;

const gallery: GalleryModule<PatternSectionId> = {
  section: "content",
  title: "MarkdownText",
  demos: [
    { name: "A project's requirements: headings one level down, lists, a table, task lists, code", render: () => <MarkdownText markdown={REQUIREMENTS} testId="gallery-markdown" /> },
    { name: "Hebrew text reads right to left (dir=auto); code stays left to right", render: () => <MarkdownText markdown={"## דרישות\n\nלהריץ את הבדיקות: `yarn test:run`.\n\n- ראשון\n- שני"} testId="gallery-markdown-he" /> },
    { name: "Unsafe content stays text: no HTML, no scripts, no javascript: links", render: () => <MarkdownText markdown={"<b>raw html</b> is dropped; {1 + 1} is text; [a link](javascript:alert(1)) is only its words."} testId="gallery-markdown-unsafe" /> },
    { name: "htmlAsText: raw HTML shown as its text, for Markdown saved as text (a Jira description's preview)", render: () => <MarkdownText markdown={"Approved by <user>, <when>; <b>raw html</b> reads as written."} htmlAsText testId="gallery-markdown-html-as-text" /> },
  ],
};

export default gallery;
