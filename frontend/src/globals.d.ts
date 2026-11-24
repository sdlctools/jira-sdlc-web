/** The app's version, from `package.json` — defined by `vite.config.ts`. */
declare const __APP_VERSION__: string;

interface ImportMetaEnv {
  /** The API's origin when it is not the page's own (the dev server proxies `/api`). Default `""`. */
  readonly VITE_API_BASE_URL?: string;
}
