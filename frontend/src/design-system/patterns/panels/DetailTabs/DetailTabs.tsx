import { useState, type ReactNode } from "react";
import Box from "@mui/material/Box";

import { PanelTabs, tabPanelProps } from "../../../components/tabs";

export type DetailTab = { id: string; label: string; content: ReactNode };

export type DetailTabsProps = {
  /** The record's sections, one per tab; only the selected one is on the page. */
  tabs: readonly DetailTab[];
  /** The tab on screen (controlled, e.g. from the URL); absent, the component keeps it, the first tab first. */
  tab?: string;
  onTabChange?: (id: string) => void;
  /** What every tab shares (status, facts, actions): the inline-end column's top; above the tabs on a narrow screen. */
  aside?: ReactNode;
  /** The aside's `complementary` name. */
  asideLabel: string;
  /** The tab strip's accessible name. */
  tabsLabel: string;
  /** The aside column's width on a wide screen, in px. */
  asideWidth?: number;
  /** The root's test id; `-tabs`, `-tab-<id>`, `-panel`, `-aside`. Also the tabs' id prefix, so unique on the page. */
  testId: string;
};

/**
 * **A record's detail body**: its sections as tabs in the main column and
 * what they all share in an aside at the top of the inline-end column
 * (on the left in RTL). Under `md` the aside comes first, above the tabs.
 * Controlled with `tab` + `onTabChange`, or uncontrolled (the first tab at
 * first); a `tab` no entry names shows the first tab.
 */
function DetailTabs({ tabs, tab, onTabChange, aside, asideLabel, tabsLabel, asideWidth = 360, testId }: DetailTabsProps) {
  const [innerTab, setInnerTab] = useState<string | undefined>(undefined);
  const active = tabs.find((entry) => entry.id === (tab ?? innerTab)) ?? tabs[0];

  const handleTabChange = (id: string) => {
    if (tab === undefined) setInnerTab(id);
    onTabChange?.(id);
  };

  return (
    <Box
      data-testid={testId}
      sx={{
        display: "grid",
        gap: 3,
        alignItems: "start",
        gridTemplateColumns: { xs: "minmax(0, 1fr)", md: aside === undefined ? "minmax(0, 1fr)" : `minmax(0, 1fr) ${asideWidth}px` },
      }}
    >
      <Box sx={{ minWidth: 0, order: { xs: 2, md: 1 } }}>
        <PanelTabs
          tabs={tabs.map((entry) => ({ id: entry.id, label: entry.label }))}
          value={active?.id ?? false}
          onChange={handleTabChange}
          size="tall"
          fullWidth={false}
          ariaLabel={tabsLabel}
          idPrefix={testId}
          testId={`${testId}-tabs`}
          tabTestIdPrefix={testId}
        />
        {active !== undefined && (
          <Box {...tabPanelProps(testId, active.id)} data-testid={`${testId}-panel`} sx={{ pt: 2, minWidth: 0 }}>
            {active.content}
          </Box>
        )}
      </Box>
      {aside !== undefined && (
        <Box
          component="aside"
          aria-label={asideLabel}
          data-testid={`${testId}-aside`}
          sx={{ minWidth: 0, order: { xs: 1, md: 2 }, display: "flex", flexDirection: "column", gap: 2 }}
        >
          {aside}
        </Box>
      )}
    </Box>
  );
}

export default DetailTabs;
