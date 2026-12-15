import { isValidElement, type ComponentPropsWithoutRef, type ElementType, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { MermaidDiagram, type MermaidDiagramLabels } from "../MermaidDiagram";

/**
 * **Markdown drawn in the design system** — the one map of Markdown
 * elements to MUI that both an MDX page (`<Content components={…} />`) and
 * `MarkdownText` render with, so a page and a project's requirements look
 * the same. Ported from talking-head-web's Blog (`mdxComponents.tsx`).
 *
 * - **Headings shift down** by `headingOffset` (default 1): the page's own
 *   title is its one `h1`, so a `#` in the text is an `h2`, a `##` an `h3`.
 * - **Links**: an address starting with `/` goes through `internalLink`
 *   (the screen passes react-router's `Link`; the design system knows no
 *   route); `http(s):`, `mailto:` and `#` are plain links; any other
 *   scheme (`javascript:`, `data:`) is drawn as its text, not a link.
 * - Code, inline code and file paths read left to right in either
 *   direction; prose follows the page.
 * - A fenced `mermaid` block is drawn by `MermaidDiagram` when the screen
 *   gives `diagramLabels` (its words); without them it stays code.
 */
export type MarkdownComponentsOptions = {
  /** How many levels a heading moves down: 1 makes `#` an `h2`. */
  headingOffset?: number;
  /** What an in-app address (`/plans/3`) renders through — react-router's `Link`. Absent, a plain anchor. */
  internalLink?: ElementType;
  /** What a screen reader hears for a task list's box (`- [x]`), in the page's language. Absent, the box is only drawn. */
  taskLabels?: { done: string; open: string };
  /** The words of a drawn diagram (`MermaidDiagram`), in the page's language. Absent, a `mermaid` block stays code. */
  diagramLabels?: MermaidDiagramLabels;
  /** The test id of each drawn diagram. */
  diagramTestId?: string;
};

/** Read by a screen reader, not drawn. */
const VISUALLY_HIDDEN = { position: "absolute", width: 1, height: 1, p: 0, m: -1, overflow: "hidden", clip: "rect(0 0 0 0)", whiteSpace: "nowrap", border: 0 } as const;

type Level = 1 | 2 | 3 | 4 | 5 | 6;
const VARIANT: Record<Level, "h4" | "h5" | "h6" | "subtitle1" | "subtitle2"> = {
  1: "h4", 2: "h5", 3: "h6", 4: "subtitle1", 5: "subtitle2", 6: "subtitle2",
};

/** Whether an address may be a link: in-app, a fragment, a relative path, the web or mail. */
export const isSafeHref = (href: string): boolean => {
  const address = href.trim();
  // `//host` is another site with the page's scheme: not a relative path.
  if (address.startsWith("//")) return false;
  // A scheme: only the web's and mail's.
  if (/^[a-z][a-z0-9+.-]*:/i.test(address)) return /^(?:https?|mailto):/i.test(address);
  return true;
};

/** The source of a fenced `mermaid` block: `<pre><code class="language-mermaid">…</code></pre>`. */
const mermaidSource = (children: ReactNode): string | null => {
  if (!isValidElement<{ className?: string; children?: ReactNode }>(children)) return null;
  const { className, children: text } = children.props;
  if (!/(?:^|\s)language-mermaid(?:\s|$)/.test(className ?? "") || typeof text !== "string") return null;
  return text.replace(/\n$/, "");
};

export const markdownComponents = ({ headingOffset = 1, internalLink, taskLabels, diagramLabels, diagramTestId = "markdown-diagram" }: MarkdownComponentsOptions = {}) => {
  const heading = (written: Level) => {
    const level = Math.min(6, written + headingOffset) as Level;
    const component = `h${level}` as const;
    return function Heading({ children, id }: ComponentPropsWithoutRef<"h2">) {
      return (
        <Typography variant={VARIANT[level]} component={component} id={id} sx={{ fontWeight: 600, mt: level <= 3 ? 3 : 2, mb: 1 }}>
          {children}
        </Typography>
      );
    };
  };
  return {
    h1: heading(1), h2: heading(2), h3: heading(3), h4: heading(4), h5: heading(5), h6: heading(6),
    p: ({ children }: ComponentPropsWithoutRef<"p">) => (
      <Typography variant="body1" sx={{ mt: 0.5, mb: 1.5 }}>{children}</Typography>
    ),
    a: ({ href = "", children }: ComponentPropsWithoutRef<"a">) => {
      if (!isSafeHref(href)) return <>{children}</>;
      if (href.startsWith("/") && internalLink !== undefined) return <Link component={internalLink} to={href}>{children}</Link>;
      const external = /^https?:/i.test(href);
      return <Link href={href} {...(external ? { target: "_blank", rel: "noreferrer" } : {})}>{children}</Link>;
    },
    pre: ({ children }: ComponentPropsWithoutRef<"pre">) => {
      const source = diagramLabels !== undefined ? mermaidSource(children) : null;
      if (source !== null && diagramLabels !== undefined) {
        return <MermaidDiagram source={source} labels={diagramLabels} testId={diagramTestId} />;
      }
      return (
      <Box
        component="pre"
        dir="ltr"
        sx={{
          mt: 0, mb: 2, p: 1.5, borderRadius: 1, bgcolor: "action.hover", fontFamily: "monospace", fontSize: "0.875rem",
          whiteSpace: "pre-wrap", overflowWrap: "anywhere", textAlign: "start", "& code": { bgcolor: "transparent", p: 0 },
        }}
      >
        {children}
      </Box>
      );
    },
    code: ({ children }: ComponentPropsWithoutRef<"code">) => (
      <Box component="code" dir="ltr" sx={{ fontFamily: "monospace", fontSize: "0.875em", bgcolor: "action.hover", borderRadius: 0.5, px: 0.5, overflowWrap: "anywhere" }}>
        {children}
      </Box>
    ),
    table: ({ children }: ComponentPropsWithoutRef<"table">) => (
      <Box sx={{ overflowX: "auto", mb: 2 }}>
        <Box
          component="table"
          sx={{ borderCollapse: "collapse", "& th, & td": { border: 1, borderColor: "divider", px: 1.5, py: 0.75, textAlign: "start", verticalAlign: "top" }, "& th": { fontWeight: 600 } }}
        >
          {children}
        </Box>
      </Box>
    ),
    ul: ({ children, className }: ComponentPropsWithoutRef<"ul">) => (
      <Box component="ul" className={className} sx={{ mt: 0, mb: 1.5, paddingInlineStart: 3, "&.contains-task-list": { listStyle: "none", paddingInlineStart: 1 } }}>{children}</Box>
    ),
    ol: ({ children, start }: ComponentPropsWithoutRef<"ol">) => (
      <Box component="ol" start={start} sx={{ mt: 0, mb: 1.5, paddingInlineStart: 3 }}>{children}</Box>
    ),
    li: ({ children }: ComponentPropsWithoutRef<"li">) => (
      <Typography component="li" variant="body1" sx={{ mb: 0.5, "& > p": { m: 0 } }}>{children}</Typography>
    ),
    blockquote: ({ children }: ComponentPropsWithoutRef<"blockquote">) => (
      <Box component="blockquote" sx={{ mx: 0, mt: 0, mb: 2, paddingInlineStart: 2, borderInlineStart: "4px solid", borderColor: "divider", color: "text.secondary" }}>
        {children}
      </Box>
    ),
    // A task list's box (remark-gfm's disabled checkbox): a glyph, and its state in words for a screen reader.
    input: ({ type, checked }: ComponentPropsWithoutRef<"input">) => {
      if (type !== "checkbox") return null;
      return (
        <Box component="span" data-checked={checked === true} sx={{ marginInlineEnd: 0.75 }}>
          <Box component="span" aria-hidden="true">{checked === true ? "☑" : "☐"}</Box>
          {taskLabels !== undefined && <Box component="span" sx={VISUALLY_HIDDEN}>{checked === true ? taskLabels.done : taskLabels.open}</Box>}
        </Box>
      );
    },
    hr: () => <Box component="hr" sx={{ my: 2, border: 0, borderTop: 1, borderColor: "divider" }} />,
    img: ({ src, alt = "" }: ComponentPropsWithoutRef<"img">) =>
      typeof src === "string" && isSafeHref(src) ? <Box component="img" src={src} alt={alt} loading="lazy" sx={{ maxWidth: "100%", height: "auto" }} /> : <>{alt}</>,
  };
};
