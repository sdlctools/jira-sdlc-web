# Tabs — `src/design-system/components/tabs/`

Tab strips. Import from `components/tabs`.

Gallery: `/dev/design/tabs`.

## PanelTabs

- **Purpose** — a panel's strip of tabs: words as written (`textTransform:
  none`), no minimum tab width, `px: 1`, a divider under it.
- **Props** — `tabs: { id, label, disabled?, link? }[]`, `value: string |
  false`, `onChange?(id)`, `size?: "compact" | "tall"` (36 / 48 px),
  `fullWidth?` (default true; false sizes each tab to its words and scrolls),
  `ariaLabel`, `idPrefix?` (: each tab takes the id
  `<idPrefix>-tab-<id>` and the selected one `aria-controls` its panel; the
  host spreads `tabPanelProps(idPrefix, id)` — `role="tabpanel"`, its id,
  `aria-labelledby` its tab — on the panel it renders, so a screen reader
  names the panel by its tab; absent, the tabs carry no ids),
  `orientation?: "horizontal" | "vertical"` (: `vertical` stands the
  strip down the start edge as a sidebar of sections — the tabs stacked, their
  words at the start, the up and down arrows moving between them, the divider
  along the inline end; `fullWidth` does not apply; absent, the strip across
  the top), `testId` (each tab `<testId>-tab-<id>`).
- **Variations** — compact full width (a side panel); each tab naming its
  panel (`idPrefix`); a disabled tab; tall (a dialog's strip); vertical — a
  sidebar of sections (the theme editor's); link tabs sized to their words (a
  routed strip).
