# Content patterns — `src/design-system/patterns/content/`

Text from the server, drawn: an assistant's messages, a project's documents.
Import from `patterns/content`. Where a pattern belongs in the hierarchy:
[`README.md`](../../README.md). Copied from ControlFreak (`controlfreak@4a5ca99`),
then owned here.

Gallery: `/dev/design/patterns/content/MarkdownText`, `…/MermaidDiagram`.

## MarkdownText

- **Purpose** — Markdown as the design system's elements: headings (moved
  down by `headingOffset`, so the page keeps its one `h1`), paragraphs, lists,
  GitHub tables and task lists (remark-gfm), quotes, code (left to right in
  either direction), links and images (`markdownComponents`, one map for every
  Markdown the app shows).
- **Safety** — rendered by `react-markdown` to React elements: nothing in the
  text runs, raw HTML is dropped (`skipHtml`, no `rehype-raw`), or with
  `htmlAsText` shown as its text (each HTML node becomes a text node: never an
  element), and a link or an image with any scheme but `http(s):` or `mailto:`
  (`isSafeHref`) is drawn as its text.
- **Props** — `markdown`, `headingOffset?` (1), `internalLink?` (react-router's
  `Link`, from the screen), `taskLabels?` (a task box's words for a screen
  reader), `diagramLabels?` (with them a fenced `mermaid` block is drawn by
  `MermaidDiagram`; without, it stays code), `dense?` (body2, for a
  transcript), `htmlAsText?` (raw HTML as its text: a preview of Markdown saved
  as text, as a Jira description's, where `<KEY>` is a word), `testId`
  (`-diagram` on each diagram).

## MermaidDiagram

- **Purpose** — a fenced `mermaid` block's source drawn to SVG by the
  `mermaid` package, loaded only when a diagram is on screen (it is large).
- **Safety** — mermaid's **strict** security level with HTML labels off (no
  clicks, no HTML; mermaid sanitizes its SVG). The source is a model's or a
  document's.
- **States** (`data-state`) — `plain` (the source as code, until drawn),
  `rendered` (a named image: its `accTitle`, else `labels.diagram`; the source a
  click away), `error` (the parse error and the source as code, never a broken
  page). Its theme follows the page's light or dark scheme; it never mirrors.
- **Props** — `source`, `labels` (`diagram`, `source`, `error`), `testId`
  (`-svg`, `-source`, `-error`).
