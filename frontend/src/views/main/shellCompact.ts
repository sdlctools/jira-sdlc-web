import useMediaQuery from '@mui/material/useMediaQuery';
import type { Theme } from '@mui/material/styles';

/**
 * **The shell's one breakpoint** (WCAG 1.4.10 Reflow). Below it the window
 * has no room for the 280px rail beside a screen — at 320 CSS px, which is a
 * 1280px window at 400% zoom — so under it the rail becomes a drawer off the
 * header; above it the rail is on screen.
 */
const SHELL_COMPACT_BREAKPOINT = 'md';

/**
 * Whether the window is under the shell's breakpoint — what the shell asks,
 * and what a screen asks that has a part of its own to fold away there.
 */
export const useShellCompact = (): boolean =>
    useMediaQuery((theme: Theme) => theme.breakpoints.down(SHELL_COMPACT_BREAKPOINT));
