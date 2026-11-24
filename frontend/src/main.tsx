import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import CssBaseline from '@mui/material/CssBaseline'
import AppThemeWithLang from './theme/AppThemeWithLang'
// Side-effect import: initialises i18next before the tree reads a language.
import './i18n'
import './index.css'
// The console theme's face (JetBrains Mono, OFL). Only its @font-face rules
// load here: a browser fetches the font file when text is set in it, so a
// reader on another theme downloads nothing.
import '@fontsource-variable/jetbrains-mono'
import App from './App.tsx'

// The static <title> goes: the shell renders the page's own (`views/main/Layout.tsx`).
document.head.querySelector('title')?.remove()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppThemeWithLang>
      {/*
        `enableColorScheme` sets the `color-scheme` CSS property from the active
        scheme, so the browser's own chrome — scrollbars, form controls — follows
        the toggle instead of staying light under a dark page.
      */}
      <CssBaseline enableColorScheme />
      <App />
    </AppThemeWithLang>
  </StrictMode>,
)
