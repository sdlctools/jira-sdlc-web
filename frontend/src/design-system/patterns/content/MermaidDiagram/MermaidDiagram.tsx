// copied from controlfreak@4a5ca99: frontend/src/design-system/patterns/content/MermaidDiagram, then owned here
import { useEffect, useId, useState } from "react";
import Box from "@mui/material/Box";
import { useColorScheme, useTheme } from "@mui/material/styles";

import { InlineAlert } from "../../../components/feedback";

export type MermaidDiagramLabels = {
  /** The diagram's accessible name when its source has no `accTitle`. */
  diagram: string;
  /** The summary that shows the source under a drawn diagram ("Show the source"). */
  source: string;
  /** What the human reads when the source doesn't parse ("This diagram can't be drawn"). */
  error: string;
};

export type MermaidDiagramProps = {
  /** The diagram's Mermaid source, as written (a document's fenced `mermaid` block). */
  source: string;
  labels: MermaidDiagramLabels;
  /** The root's test id; `data-state` is `plain` (drawing), `rendered` or `error`. */
  testId: string;
};

type Drawn = { source: string; dark: boolean; svg?: string; error?: string };

const accTitle = (source: string) => /^\s*accTitle\s*:\s*(.+)$/m.exec(source)?.[1]?.trim();

/**
 * **A Mermaid diagram, drawn** — the source of a fenced `mermaid` block,
 * rendered to SVG by the `mermaid` package, loaded on first use. Claude writes
 * these, so it renders in mermaid's **strict** mode with HTML labels off (no
 * clicks, no HTML; mermaid sanitizes the SVG), its theme follows the page's
 * light or dark scheme, and it never mirrors (`dir="ltr"`). It is an image
 * with a name (its `accTitle`, else `labels.diagram`), its source a click
 * away. A source that doesn't parse shows the error and the source as code,
 * never a broken page. Until it's drawn, the source is shown as code.
 */
function MermaidDiagram({ source, labels, testId }: MermaidDiagramProps) {
  // The app's theme has CSS variables and a chosen scheme; the gallery's preview builds one
  // scheme without them, and its palette says which.
  const theme = useTheme();
  const { mode, systemMode } = useColorScheme();
  const dark = "vars" in theme && theme.vars ? (mode === "system" ? systemMode : mode) === "dark" : theme.palette.mode === "dark";
  const domId = `mermaid-${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const [drawn, setDrawn] = useState<Drawn | null>(null);

  useEffect(() => {
    let cancelled = false;
    import("mermaid")
      .then(async ({ default: mermaid }) => {
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          htmlLabels: false,
          suppressErrorRendering: true,
          theme: dark ? "dark" : "default",
        });
        await mermaid.parse(source);
        const { svg } = await mermaid.render(domId, source);
        if (!cancelled) setDrawn({ source, dark, svg });
      })
      .catch((error: unknown) => {
        if (!cancelled) setDrawn({ source, dark, error: error instanceof Error ? error.message : String(error) });
      });
    return () => { cancelled = true; };
  }, [source, dark, domId]);

  const code = (
    <Box component="pre" dir="ltr" sx={{ m: 0, p: 1.5, borderRadius: 1, bgcolor: "action.hover", fontFamily: "monospace", fontSize: "0.875rem", whiteSpace: "pre-wrap", overflowWrap: "anywhere", textAlign: "start" }}>
      {source}
    </Box>
  );
  const current = drawn !== null && drawn.source === source && drawn.dark === dark ? drawn : null;

  if (current?.error !== undefined) {
    return (
      <Box data-testid={testId} data-state="error" sx={{ display: "grid", gap: 1, mb: 2 }}>
        <InlineAlert severity="warning" detail={current.error} testId={`${testId}-error`}>{labels.error}</InlineAlert>
        {code}
      </Box>
    );
  }
  if (current?.svg === undefined) {
    return <Box data-testid={testId} data-state="plain" sx={{ mb: 2 }}>{code}</Box>;
  }
  return (
    <Box data-testid={testId} data-state="rendered" sx={{ display: "grid", gap: 1, mb: 2 }}>
      <Box
        role="img"
        aria-label={accTitle(source) ?? labels.diagram}
        dir="ltr"
        data-testid={`${testId}-svg`}
        sx={{ overflowX: "auto", "& svg": { maxWidth: "100%", height: "auto" } }}
        // mermaid's own output in strict mode: sanitized by mermaid (DOMPurify), no scripts or handlers.
        dangerouslySetInnerHTML={{ __html: current.svg }}
      />
      <Box component="details" data-testid={`${testId}-source`}>
        <Box component="summary" sx={{ cursor: "pointer", color: "text.secondary", typography: "body2" }}>{labels.source}</Box>
        <Box sx={{ mt: 1 }}>{code}</Box>
      </Box>
    </Box>
  );
}

export default MermaidDiagram;
