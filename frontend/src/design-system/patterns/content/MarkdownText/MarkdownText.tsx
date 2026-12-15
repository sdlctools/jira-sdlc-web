// copied from controlfreak@4a5ca99: frontend/src/design-system/patterns/content/MarkdownText (with its
// markdownComponents and MermaidDiagram), then owned here: rendered by react-markdown, not @mdx-js/mdx.
import { useMemo, type ElementType } from "react";
import Box from "@mui/material/Box";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { MermaidDiagramLabels } from "../MermaidDiagram";
import { markdownComponents } from "./markdownComponents";

export type MarkdownTextProps = {
  /** The Markdown, as written (an assistant's message, a project's document). */
  markdown: string;
  /** How many levels a heading moves down: 1 (the default) makes `#` an `h2` under the page's `h1`. */
  headingOffset?: number;
  /** What an in-app link (`/plans/3`) renders through — react-router's `Link`, from the screen. */
  internalLink?: ElementType;
  /** What a screen reader hears for a task list's box, in the page's language. */
  taskLabels?: { done: string; open: string };
  /** The words of a drawn diagram, in the page's language: a fenced `mermaid` block is drawn (`MermaidDiagram`). Absent, it stays code. */
  diagramLabels?: MermaidDiagramLabels;
  /** Tighter: body2 text and smaller gaps, for a transcript's messages. */
  dense?: boolean;
  /** Raw HTML shown as its text rather than dropped: a preview of Markdown that is saved as text (a Jira description), where `<KEY>` is a word, not a tag. */
  htmlAsText?: boolean;
  testId: string;
};

type MdNode = { type: string; value?: string; children?: MdNode[] };
const FLOW = new Set(["root", "blockquote", "listItem"]);

/** `htmlAsText`'s remark plugin: each raw HTML node becomes its text (a block one, a paragraph of it). */
function remarkHtmlAsText() {
  const walk = (node: MdNode) => {
    if (!node.children) return;
    node.children = node.children.map((child) => {
      if (child.type !== "html") {
        walk(child);
        return child;
      }
      const text: MdNode = { type: "text", value: child.value ?? "" };
      return FLOW.has(node.type) ? { type: "paragraph", children: [text] } : text;
    });
  };
  return (tree: MdNode) => walk(tree);
}

/**
 * **Markdown, drawn** — the text through `react-markdown` with GitHub's tables
 * and task lists (remark-gfm), every element mapped to the design system's
 * (`markdownComponents`). Nothing in the text runs: it becomes React elements,
 * raw HTML is dropped (no `rehype-raw`; `htmlAsText` shows it as its text),
 * and a link with any scheme but the web's or mail's is drawn as its text. The text's direction follows its
 * first letters (`dir="auto"`); code reads left to right.
 */
function MarkdownText({ markdown, headingOffset = 1, internalLink, taskLabels, diagramLabels, dense = false, htmlAsText = false, testId }: MarkdownTextProps) {
  const plugins = useMemo(() => (htmlAsText ? [remarkGfm, remarkHtmlAsText] : [remarkGfm]), [htmlAsText]);
  const done = taskLabels?.done;
  const open = taskLabels?.open;
  const diagram = diagramLabels?.diagram;
  const source = diagramLabels?.source;
  const error = diagramLabels?.error;
  const components = useMemo(
    () => markdownComponents({
      headingOffset,
      internalLink,
      ...(done !== undefined && open !== undefined ? { taskLabels: { done, open } } : {}),
      ...(diagram !== undefined && source !== undefined && error !== undefined ? { diagramLabels: { diagram, source, error } } : {}),
      diagramTestId: `${testId}-diagram`,
    }),
    [headingOffset, internalLink, done, open, diagram, source, error, testId],
  );
  return (
    <Box
      dir="auto"
      data-testid={testId}
      data-state="rendered"
      sx={{
        minWidth: 0,
        "& > :first-of-type": { mt: 0 },
        "& > :last-child": { mb: 0 },
        ...(dense ? { "& p, & li": { typography: "body2" }, "& p": { mb: 1 } } : {}),
      }}
    >
      <ReactMarkdown remarkPlugins={plugins} components={components} skipHtml>
        {markdown}
      </ReactMarkdown>
    </Box>
  );
}

export default MarkdownText;
