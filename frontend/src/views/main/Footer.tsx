import Box from '@mui/material/Box';
import Typography from '@mui/material/Typography';

/**
 * The app shell's footer: rendered once by `Layout`, below the sidebar + body
 * row, on every screen. It mirrors the `Header` treatment (translucent fill,
 * blur, a divider border — here on the block-start edge) and stays a dense,
 * non-scrolling strip. Every inset is a logical property, so it mirrors with
 * the language. Row-wrapping, so the strip grows a line rather than overflow
 * at 320 px (WCAG 1.4.10).
 */
const Footer = () => (
    <Box
        component="footer"
        data-testid="layout-footer"
        sx={{
            flexShrink: 0,
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            columnGap: 1.5,
            rowGap: 0.5,
            minHeight: 36,
            paddingInline: 2,
            paddingBlock: 0.5,
            color: 'text.secondary',
            bgcolor: 'background.translucent',
            backdropFilter: 'blur(8px)',
            borderTop: '1px solid',
            borderColor: 'divider',
        }}
    >
        <Typography variant="caption" data-testid="layout-footer-version" sx={{ marginInlineStart: 'auto' }}>
            v{__APP_VERSION__}
        </Typography>
    </Box>
);

export { Footer };
