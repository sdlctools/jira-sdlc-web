import { useState, type KeyboardEvent, type ReactNode } from "react";
import CloseRounded from "@mui/icons-material/CloseRounded";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { PanelTabs, tabPanelProps } from "../../../components/tabs";
import { IconAction } from "../../../components/toolbars";

export type InspectorTab = { id: string; label: string; content: ReactNode };

export type InspectorPanelProps = {
  title: ReactNode;
  subtitle?: ReactNode;
  /** Shown at the end of the header (a StateBadge, actions). */
  headerEnd?: ReactNode;
  tabs: readonly InspectorTab[];
  tab?: string;
  onTabChange?: (id: string) => void;
  onClose?: () => void;
  closeLabel: string;
  ariaLabel: string;
  testId: string;
};

/**
 * **The right-hand inspector**: a header (title, subtitle, header-end
 * slot, close), a tab strip (`PanelTabs`) and a scrolling content area; the
 * header stays while the content scrolls. `Escape` inside the panel calls
 * `onClose`. Controlled with `tab` + `onTabChange`, or uncontrolled (the
 * first tab at first).
 */
function InspectorPanel({ title, subtitle, headerEnd, tabs, tab, onTabChange, onClose, closeLabel, ariaLabel, testId }: InspectorPanelProps) {
  const [innerTab, setInnerTab] = useState<string | undefined>(undefined);
  const activeId = tab ?? innerTab ?? tabs[0]?.id;
  const active = tabs.find((entry) => entry.id === activeId) ?? tabs[0];

  const handleTabChange = (id: string) => {
    if (tab === undefined) setInnerTab(id);
    onTabChange?.(id);
  };

  const handleKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape" && onClose !== undefined) onClose();
  };

  return (
    <Box
      component="section"
      role="complementary"
      aria-label={ariaLabel}
      data-testid={testId}
      onKeyDown={handleKeyDown}
      sx={{ display: "flex", flexDirection: "column", minHeight: 0, height: "100%", bgcolor: "background.paper" }}
    >
      <Box sx={{ display: "flex", alignItems: "flex-start", gap: 1, px: 2, pt: 1.5, pb: 1, flexShrink: 0 }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="subtitle1" component="h2" sx={{ fontWeight: 600, overflowWrap: "anywhere" }}>
            {title}
          </Typography>
          {subtitle !== undefined && (
            <Typography variant="body2" sx={{ color: "text.secondary", overflowWrap: "anywhere" }}>
              {subtitle}
            </Typography>
          )}
        </Box>
        {headerEnd}
        {onClose !== undefined && (
          <IconAction label={closeLabel} onClick={onClose} testId={`${testId}-close`}>
            <CloseRounded fontSize="small" />
          </IconAction>
        )}
      </Box>
      <PanelTabs
        tabs={tabs.map((entry) => ({ id: entry.id, label: entry.label }))}
        value={active?.id ?? false}
        onChange={handleTabChange}
        ariaLabel={ariaLabel}
        idPrefix={testId}
        testId={`${testId}-tabs`}
      />
      {active !== undefined && (
        <Box {...tabPanelProps(testId, active.id)} data-testid={`${testId}-panel`} sx={{ flex: 1, minHeight: 0, overflowY: "auto", p: 2 }}>
          {active.content}
        </Box>
      )}
    </Box>
  );
}

export default InspectorPanel;
