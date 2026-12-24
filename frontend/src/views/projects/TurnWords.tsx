import { useMemo } from "react";
import Box from "@mui/material/Box";

import { MarkdownText } from "../../design-system/patterns/content";
import { splitPage } from "../../lib/extension";
import { AddressChip, ElementTile } from "./PageToolsParts";

/**
 * **What a turn was sent**: its words, as Markdown, and what the Chrome extension added to them (backlog 938) as the
 * composer showed it: the page's address as a chip, the element picked in it as a tile. Claude got both as a block of
 * text after the words (`withPage`); a message whose block isn't exactly that one is shown as it was written.
 */
export default function TurnWords({ message, testId }: { message: string; testId: string }) {
  const { words, address, element } = useMemo(() => splitPage(message), [message]);
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1, minWidth: 0 }}>
      {words !== "" && <MarkdownText markdown={words} headingOffset={3} dense testId={testId} />}
      {address !== null && <AddressChip address={address} testId={`${testId}-page-address`} />}
      {element !== null && (
        <Box sx={{ display: "flex", border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden", alignSelf: "flex-start" }}>
          <ElementTile element={element} testId={`${testId}-page-element`} />
        </Box>
      )}
    </Box>
  );
}
