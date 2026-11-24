# Panels patterns — `src/design-system/patterns/panels/`

Panels that frame other content: a record's tabbed detail body, a
resizable split and the inspector that sits in its end pane. Import from
`patterns/panels`. Where a pattern belongs in the hierarchy:
[`README.md`](../../README.md).

Gallery: `/dev/design/patterns/panels/DetailTabs`,
`/dev/design/patterns/panels/InspectorPanel` and
`/dev/design/patterns/panels/SplitPanes`.

## DetailTabs

- **Purpose** — a record's detail body (a project page): its sections as
  tabs in the main column, and what every tab shares (status, facts,
  actions) in an aside at the top of the inline-end column. Under `md`
  the aside comes first, above the tabs. Only the selected tab's content
  is on the page.
- **Props** — `tabs` (`{ id, label, content }`), `tab?` + `onTabChange?`
  (controlled, e.g. from the URL; uncontrolled by default, the first tab
  first; an unknown `tab` shows the first), `aside?` (absent, the tabs take
  the whole width), `asideLabel` (the aside's `complementary` name),
  `tabsLabel` (the strip's name), `asideWidth?` (360 px), `testId` (`-tabs`,
  `-tab-<id>`, `-panel`, `-aside`; also the tabs' id prefix).
- **Built from** — `PanelTabs` (tall, sized to their words, scrollable);
  the panel carries `tabPanelProps`.
- **Variations** — with an aside; without one.

## InspectorPanel

- **Purpose** — the right-hand panel: a header (title, subtitle, a
  header-end slot, close), a tab strip and a scrolling content area; the
  header stays while the content scrolls.
- **Props** — `title`, `subtitle?`, `headerEnd?`, `tabs` (`{ id, label,
  content }`), `tab?` + `onTabChange?` (controlled; uncontrolled by
  default, the first tab first), `onClose?` (absent, no close button),
  `closeLabel`, `ariaLabel` (the panel's `complementary` name), `testId`
  (`-close`, `-tabs`, `-panel`).
- **Keys** — `Escape` inside the panel calls `onClose`. Built from
  `PanelTabs` and `IconAction`; each tab names its panel
  (`tabPanelProps`).
- **Variations** — three tabs inside a `SplitPanes`; uncontrolled with no
  close button.

## SplitPanes

- **Purpose** — resizable panes, `start | middle | end` (two panes
  without `end`): the middle takes the room that is left, and each split
  is a separator the reader drags or moves from the keyboard.
- **Props** — `start`, `middle`, `end?`, `startWidth?` (280), `endWidth?`
  (380), `minWidth?` per pane (160), `startSeparatorLabel`,
  `endSeparatorLabel`, `storageKey?` (the widths in `localStorage`),
  `testId` (`-start`, `-middle`, `-end`, `-start-separator`,
  `-end-separator`).
- **Separators** — `role="separator"`, `aria-orientation="vertical"`,
  `aria-valuenow` in px, focusable; ←/→ move 16 px (64 px with Shift) and
  pointer drag moves freely, both holding `minWidth`. Logical layout:
  `start` is on the right in RTL, and the arrows follow the visual side.
- **Variations** — three panes; two panes with stored widths.
