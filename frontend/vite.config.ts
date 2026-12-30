import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { configDefaults, defineConfig } from 'vitest/config'

import { EXTENSION_ORIGIN } from './src/lib/extension.ts'

/*
  An instance (./stack --instance N) serves at its own port, named i<N>.localhost (stack.d/README.md),
  and proxies to its own API: JSW_BIND_HOST, JSW_FRONTEND_PORT and JSW_API_ORIGIN. Unset or empty: the
  main stack's. Vite answers *.localhost by default (server.allowedHosts).
*/
const bindHost = process.env.JSW_BIND_HOST || '127.0.0.1'
const port = Number(process.env.JSW_FRONTEND_PORT) || 8790
const apiOrigin = process.env.JSW_API_ORIGIN || 'http://127.0.0.1:8590'
// changeOrigin false: Django sees the browser's Host (i<N>.localhost), not the proxy target's address.
const toApi = { target: apiOrigin, changeOrigin: false }

const { version } = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')) as { version: string }

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // The footer's version (`src/globals.d.ts`). Vitest honours `define` too.
  define: { __APP_VERSION__: JSON.stringify(version) },
  /*
    The dev server: 127.0.0.1:8790 in the main checkout (stack.d/resources.conf). The API and the
    admin are proxied to Django, so the session cookie and the CSRF token are same-origin.
  */
  server: {
    host: bindHost,
    port,
    strictPort: true,
    // Framed by itself and by the playground chat's extension (extension/), by no other page: another app on 127.0.0.1
    // is the same site to the browser, so in its frame a click would be the signed-in user's.
    headers: { 'Content-Security-Policy': `frame-ancestors 'self' ${EXTENSION_ORIGIN}` },
    // Nor read by one: Vite's default lets every page on this machine read what we answer, the API's answers through the
    // proxy too. The app calls its API on its own origin, and the extension reads by its host permissions.
    cors: false,
    proxy: { '/api': toApi, '/admin': toApi, '/static': toApi },
  },
  /*
    Pre-bundle what every screen imports, not only what `index.html` reaches:
    the design gallery is a lazy, dev-only route, so without this its MUI
    imports are found on its first visit, Vite re-optimises, and that first
    load fails ("Outdated Optimize Dep") until a reload.
  */
  optimizeDeps: { entries: ["index.html", "src/**/*.tsx", "!src/**/*.test.tsx", "!src/test/**"] },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    // Every test sees UTC, whatever the PC or the shell says: a time on the page is shown in the reader's own zone, so
    // a test that reads one passed only where the zone was UTC (src/test/timeZone.test.ts).
    env: { TZ: 'UTC' },
    /*
      Vitest's default is 5 s per test; a screen rendered through the whole
      shell under full parallelism can come close on a loaded machine. A real
      hang still fails.
    */
    testTimeout: 20000,
    /*
      Two groups, split by file name so no test moves to join one:
      - `unit`: every `*.test.ts` — pure logic; none renders (`yarn test:unit`) — and the Chrome extension's
        (`extension/*.test.js`, plain JavaScript as it is loaded).
      - `ui`: every `*.test.tsx` — components and screens on jsdom (`yarn test:ui`).
      `yarn test:run` runs both once; `yarn test` watches.
    */
    projects: [
      { extends: true, test: { name: 'unit', include: ['src/**/*.test.ts', 'extension/*.test.js'] } },
      { extends: true, test: { name: 'ui', include: ['src/**/*.test.tsx'] } },
    ],
    exclude: [...configDefaults.exclude],
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/test/**',
        // The bootstrap: nothing renders it, and a test that did would only be
        // asserting that React mounts.
        'src/main.tsx',
        // Type-only modules emit no runtime code, so v8 would score them 0%.
        'src/**/*.d.ts',
      ],
    },
  },
})
