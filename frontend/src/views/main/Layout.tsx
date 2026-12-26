import { useContext, useState, useRef, useEffect, useCallback, useSyncExternalStore, type MouseEvent } from 'react';
import AppBar from '@mui/material/AppBar';
import Button from '@mui/material/Button';
import AccountCircleRoundedIcon from '@mui/icons-material/AccountCircleRounded';
import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import Toolbar from '@mui/material/Toolbar';
import Typography from '@mui/material/Typography';
import MenuRoundedIcon from '@mui/icons-material/MenuRounded';
import AppsRoundedIcon from '@mui/icons-material/AppsRounded';
import SettingsRoundedIcon from '@mui/icons-material/SettingsRounded';
import { Link as RouterLink, Outlet, useLocation, useMatches } from 'react-router';
import { useTranslation } from 'react-i18next';
import { NavDrawer } from '../../design-system/components/navigation';
import { IconAction } from '../../design-system/components/toolbars';
import { AnchoredMenu } from '../../design-system/components/menus';
import { AuthContext } from '../auth/AuthProvider';
import { visuallyHidden } from '../../design-system/components/a11y';
import ColorModeIconDropdown from '../../theme/ColorModeIconDropdown';
import LanguageSwitch from '../../theme/LanguageSwitch';
import DatabaseDownBanner from './DatabaseDownBanner';
import InstanceBanner from './InstanceBanner';
import LoginRequestsNotice from './LoginRequestsNotice';
import SideBar from './Sidebar';
import { Footer } from './Footer';
import { useShellCompact } from './shellCompact';
import { asksCollapsedSidebar, pageTitleOf, screenIdOf, titleKeyOf } from './routeHandle';
import { useSidebarCollapsed } from './sidebarState';
import { createPageTitleStore, PageTitleContext } from './pageTitle';

/**
 * The nav rail's width, in pixels. Its content is fixed-width (an icon, a
 * label, one level of indent), so it takes a fixed width and the body keeps
 * everything the rail does not need.
 */
const SIDEBAR_WIDTH_PX = 280;
/** Collapsed: a rail of icons — one small icon button and the rail's padding. */
const SIDEBAR_RAIL_WIDTH_PX = 56;

/**
 * The staff session (copied from controlfreak@f0ef543's header): the user's name opening a menu
 * with Sign out, or a Sign in link that comes back to this page. Safe without a provider.
 */
const AccountMenu = () => {
    const { t } = useTranslation();
    const location = useLocation();
    const auth = useContext(AuthContext);
    const session = auth?.session ?? null;
    const logout = auth?.logout ?? (async () => {});
    const [anchor, setAnchor] = useState<HTMLElement | null>(null);
    if (session?.authenticated && session.is_staff) {
        return (
            <>
                <Button size="small" startIcon={<AccountCircleRoundedIcon />} onClick={(e) => setAnchor(e.currentTarget)} data-testid="layout-account-button" aria-label={t('auth.signedInAs', { username: session.username })} sx={{ textTransform: 'none' }}>
                    <span dir="auto">{session.username}</span>
                </Button>
                <AnchoredMenu anchorEl={anchor} onClose={() => setAnchor(null)} testId="layout-account-menu" entries={[
                    { id: 'sign-out', label: t('auth.signOut'), onClick: () => { void logout(); } },
                ]} />
            </>
        );
    }
    if (location.pathname === '/login') return null;
    const next = `${location.pathname}${location.search}`;
    return (
        <Button size="small" component={RouterLink} to={`/login?next=${encodeURIComponent(next)}`} data-testid="layout-sign-in" sx={{ textTransform: 'none' }}>
            {t('auth.signIn')}
        </Button>
    );
};

const Header = ({ compact, onOpenNav }: { compact: boolean; onOpenNav: () => void }) => {
    const onSettings = useLocation().pathname.startsWith('/settings');
    const { t } = useTranslation();

    return (
        <AppBar
            position="static"
            elevation={0}
            data-testid="layout-header"
            sx={{
                flexShrink: 0,
                color: 'text.primary',
                bgcolor: 'background.translucent',
                backdropFilter: 'blur(8px)',
                borderBottom: '1px solid',
                borderColor: 'divider',
            }}
        >
            <Toolbar variant="dense" sx={{ gap: compact ? 1 : 2, minHeight: 56 }}>
                {/*
                    Under the breakpoint the sidebar is a drawer, and this is
                    what opens it — a real button with a required name, in the
                    bar that already holds the shell's controls.
                */}
                {compact && (
                    <IconAction
                        label={t('shell.openNav')}
                        onClick={onOpenNav}
                        edge="start"
                        testId="layout-nav-button"
                    >
                        <MenuRoundedIcon fontSize="small" />
                    </IconAction>
                )}

                <Box
                    component={RouterLink}
                    to="/"
                    sx={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 1.25,
                        color: 'text.primary',
                        textDecoration: 'none',
                        minWidth: 0,
                        // Pushes everything after it to the far end of the bar,
                        // in whichever direction "far end" currently means.
                        marginInlineEnd: 'auto',
                    }}
                >
                    <Box
                        aria-hidden
                        sx={{
                            width: 30,
                            height: 30,
                            borderRadius: 1,
                            display: 'grid',
                            placeItems: 'center',
                            flexShrink: 0,
                            bgcolor: 'primary.main',
                            color: 'primary.contrastText',
                        }}
                    >
                        <AppsRoundedIcon fontSize="small" />
                    </Box>
                    {/*
                        Under the breakpoint the name goes out of sight rather
                        than away: the mark alone is the home link, and the
                        words stay its accessible name.
                    */}
                    <Typography
                        component="span"
                        sx={{
                            fontWeight: 800,
                            letterSpacing: '-0.01em',
                            ...(compact ? visuallyHidden : {}),
                        }}
                    >
                        {t('app.brandText')}
                    </Typography>
                </Box>

                <Stack direction="row" spacing={compact ? 0.5 : 1} sx={{ alignItems: 'center' }}>
                    {/* Under the breakpoint, the language's short code. */}
                    <AccountMenu />
                    <LanguageSwitch compact={compact} />
                    <ColorModeIconDropdown />
                    {/* Settings: the app's own chrome, so here and not among the sidebar's screens. */}
                    <IconAction
                        label={t('shell.settings')}
                        link={{ component: RouterLink, to: '/settings' }}
                        color={onSettings ? 'primary' : 'default'}
                        testId="layout-settings-link"
                    >
                        <SettingsRoundedIcon fontSize="small" />
                    </IconAction>
                </Stack>
            </Toolbar>
        </AppBar>
    );
};

/** The `main` landmark's id — the skip link's target. */
const MAIN_ID = 'main-content';

/**
 * **Skip to main content** (WCAG 2.4.1) — the first stop of the tab order,
 * out of sight until it has the focus. It moves the focus itself rather than
 * following its `#` (which would add a history entry the router then reads as
 * a navigation); the `href` keeps it a real link.
 */
const SkipLink = ({ onSkip }: { onSkip: () => void }) => {
    const { t } = useTranslation();
    return (
        <Box
            component="a"
            href={`#${MAIN_ID}`}
            onClick={(event: MouseEvent) => {
                event.preventDefault();
                onSkip();
            }}
            data-testid="layout-skip-link"
            sx={(theme) => ({
                ...visuallyHidden,
                '&:focus': {
                    clip: 'auto',
                    width: 'auto',
                    height: 'auto',
                    margin: 0,
                    overflow: 'visible',
                    zIndex: theme.zIndex.tooltip,
                    insetBlockStart: 8,
                    insetInlineStart: 8,
                    px: 2,
                    py: 1,
                    borderRadius: 1,
                    bgcolor: 'background.paper',
                    color: 'text.primary',
                    boxShadow: theme.shadows[4],
                    ...theme.mixins.focusRing,
                },
            })}
        >
            {t('shell.skipToMain')}
        </Box>
    );
};

/**
 * **The app shell**: the header (brand, language, colour mode), the nav rail
 * at the inline start — a drawer under the breakpoint — the screen in the
 * body, and the footer. Every screen is a child route rendered through the
 * `<Outlet />`; the rail follows the route (`Sidebar.tsx`).
 */
const DefaultLayout = () => {
    /*
      The shell's one breakpoint. A media query rather than a CSS one, because
      what changes is not only the styling: under it the rail is a drawer (a
      different element, mounted only while it is open).
    */
    const compact = useShellCompact();

    /*
      The navigation drawer, open only under the breakpoint. It closes on a
      navigation — `location.key` changes on every one, a link to the route
      already shown included — and when the window grows back past the
      breakpoint, where the rail is on screen. Both are adjusted during render
      against what was last seen, React's own answer to "reset state when a
      value changes"; an effect would paint the open drawer for a frame first.
    */
    const location = useLocation();
    const [navOpen, setNavOpen] = useState(false);
    const [seenLocationKey, setSeenLocationKey] = useState(location.key);
    if (seenLocationKey !== location.key) {
        setSeenLocationKey(location.key);
        if (navOpen) setNavOpen(false);
    }
    if (navOpen && !compact) setNavOpen(false);
    const openNav = useCallback(() => setNavOpen(true), []);
    const closeNav = useCallback(() => setNavOpen(false), []);

    /*
      The page: its title from the route's handle and the record a screen
      reports (`pageTitle.ts`): the document's `<title>`, the `main`
      landmark's name and — unless the screen renders its own — the page's
      one `h1`, visually hidden. The `<title>` is rendered, not written in an
      effect: React 19 hoists it into `<head>`.
    */
    const matches = useMatches();
    const { t } = useTranslation();
    /*
      The sidebar's width: the reader's choice, unless the screen asks for the
      room (`sidebarState.ts`). Only above the breakpoint — under it the
      sidebar is a drawer, always whole.
    */
    const [navCollapsed, toggleNavCollapsed] = useSidebarCollapsed(screenIdOf(matches), asksCollapsedSidebar(matches));
    const [pageStore] = useState(createPageTitleStore);
    const detail = useSyncExternalStore(pageStore.subscribe, pageStore.getDetail, pageStore.getDetail);
    const ownHeading = useSyncExternalStore(pageStore.subscribe, pageStore.getOwnHeadings, pageStore.getOwnHeadings) > 0;
    const titleKey = titleKeyOf(matches);
    const { title, heading } = pageTitleOf(
        titleKey === undefined ? undefined : t(titleKey),
        detail,
        t('app.brandText'),
    );

    const mainRef = useRef<HTMLElement>(null);
    /** The shell's hidden `h1` took the focus, and a screen's own may yet replace it. */
    const shellHeadingFocusedRef = useRef(false);
    const focusMain = useCallback(() => mainRef.current?.focus(), []);
    const focusPageHeading = useCallback(() => {
        const main = mainRef.current;
        if (main === null) return;
        const h1 = main.querySelector<HTMLElement>('h1');
        if (h1 === null) {
            main.focus();
            return;
        }
        // A screen's own heading is not focusable; made so for this, and only
        // by script (`-1`), so the tab order does not change.
        if (!h1.hasAttribute('tabindex')) h1.setAttribute('tabindex', '-1');
        h1.focus();
        shellHeadingFocusedRef.current = h1.dataset.shellHeading !== undefined;
    }, []);

    /*
      A move to another screen takes the focus to its heading, which a screen
      reader then reads — the page it has arrived on. Not on the first load
      (the browser announces the page), and not within a screen: the screen is
      its route's title key, so a query string or a Settings tab leaves the
      focus where it was. After a tick, so the new screen has mounted and said
      whether it renders its own heading.
    */
    const screenId = screenIdOf(matches);
    const shownScreenRef = useRef<string | null>(null);
    useEffect(() => {
        const previous = shownScreenRef.current;
        shownScreenRef.current = screenId;
        if (previous === null || previous === screenId) return;
        const timer = setTimeout(focusPageHeading, 0);
        return () => clearTimeout(timer);
    }, [screenId, focusPageHeading]);

    /*
      A screen whose heading arrives after its record (a record being fetched)
      replaces the shell's hidden one while it has the focus — which would
      drop the focus on the body. Hand it on to the new heading.
    */
    useEffect(() => {
        if (!ownHeading || !shellHeadingFocusedRef.current) return;
        shellHeadingFocusedRef.current = false;
        const active = document.activeElement;
        if (active === null || active === document.body) focusPageHeading();
    }, [ownHeading, focusPageHeading]);

    return (
        <PageTitleContext.Provider value={pageStore}>
            <title>{title}</title>
            <Box
                data-testid="layout-root"
                sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    bgcolor: 'background.default',
                    color: 'text.primary',
                    height: '100vh',
                    width: '100vw',
                    overflow: 'hidden',
                }}
            >
                <SkipLink onSkip={focusMain} />
                <Header compact={compact} onOpenNav={openNav} />
                <DatabaseDownBanner />

                <Box
                    data-testid="layout-wrapper"
                    sx={{
                        display: 'flex',
                        flexGrow: 1,
                        // Without this the row refuses to shrink below its
                        // content and pushes the shell past the viewport.
                        minHeight: 0,
                        overflow: 'hidden',
                    }}
                >
                    {/*
                        The rail, or — under the breakpoint — the drawer it
                        becomes, opened from the header and holding exactly the
                        same thing.
                    */}
                    {compact ? (
                        <NavDrawer
                            open={navOpen}
                            onClose={closeNav}
                            label={t('nav.ariaLabel')}
                            width={SIDEBAR_WIDTH_PX}
                            testId="layout-nav-drawer"
                        >
                            <SideBar />
                        </NavDrawer>
                    ) : (
                        <Box
                            data-testid="layout-sidebar-container"
                            data-collapsed={navCollapsed ? '' : undefined}
                            sx={(theme) => ({
                                width: `${navCollapsed ? SIDEBAR_RAIL_WIDTH_PX : SIDEBAR_WIDTH_PX}px`,
                                flexShrink: 0,
                                display: 'flex',
                                flexDirection: 'column',
                                transition: theme.transitions.create('width', {
                                    duration: theme.transitions.duration.shorter,
                                }),
                            })}
                        >
                            <SideBar collapsed={navCollapsed} onToggleCollapsed={toggleNavCollapsed} />
                        </Box>
                    )}

                    {/*
                        The screen — the `main` landmark, named by the page's
                        title. It scrolls, not the window, so the header,
                        rail and footer stay put.
                    */}
                    <Box
                        component="main"
                        id={MAIN_ID}
                        ref={mainRef}
                        tabIndex={-1}
                        aria-label={heading}
                        data-testid="layout-main"
                        sx={{
                            // Everything the rail does not take. `minWidth: 0`
                            // so a wide table cannot push this past the window.
                            flexGrow: 1,
                            minWidth: 0,
                            overflowY: 'auto',
                            outline: 'none',
                            // Named, for what sticks to the edge of the screen above it (a chat's header).
                            '--main-padding': (theme) => ({ xs: theme.spacing(2), md: theme.spacing(3) }),
                            p: 'var(--main-padding)',
                        }}
                    >
                        {!ownHeading && (
                            <Box
                                component="h1"
                                data-shell-heading=""
                                data-testid="layout-page-heading"
                                sx={{ ...visuallyHidden, '&:focus': { outline: 'none' } }}
                            >
                                {heading}
                            </Box>
                        )}
                        <Box sx={{ mb: 2, '&:empty': { display: 'none' } }}><InstanceBanner /></Box>
                        <Box sx={{ mb: 2, '&:empty': { display: 'none' } }}><LoginRequestsNotice /></Box>
                        <Outlet />
                    </Box>
                </Box>

                <Footer />
            </Box>
        </PageTitleContext.Provider>
    );
};

export { DefaultLayout };
