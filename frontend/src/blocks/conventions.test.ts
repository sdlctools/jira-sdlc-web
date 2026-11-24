import { describeTierConventions } from "../test/tierConventions";
import { BLOCK_FAMILIES } from "./families";

/*
  The blocks' house rules — the design system's
  (`src/test/tierConventions.ts`), plus a `fixtures.ts` in every block's
  folder that only its gallery and its test import. A family is
  registered before its first block, so an empty one is allowed. Every
  block is a row of `docs/design/blocks.md`.
*/

describeTierConventions({
  tier: "blocks",
  sources: import.meta.glob<string>("./**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }),
  sections: BLOCK_FAMILIES,
  everySectionFilled: false,
  fixtures: true,
  docs: {
    sources: import.meta.glob<string>("../../docs/design/blocks.md", { query: "?raw", import: "default", eager: true }),
    file: () => "blocks.md",
    form: "row",
  },
});
