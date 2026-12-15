import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { appRoutes } from "../routes";
import AppThemeWithLang from "../theme/AppThemeWithLang";
import { AuthProvider } from "../views/auth/AuthProvider";

/**
 * **The whole app at `path`**: the real route table under a memory router,
 * inside the app's theme — the shell, the sidebar and the screen, as a
 * reader at that address sees them. No language prefix: the browser router's
 * `basename` is what adds one (`App.tsx`), and a test sets the language with
 * `i18n.changeLanguage` instead. Returns the router too, so a test can read
 * where a click took it (`router.state.location.pathname`). The session comes from
 * `api/auth` (`AuthProvider`): a test that needs a staff user mocks that module.
 */
export const renderApp = (path = "/") => {
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] });
  const view = render(
    <AppThemeWithLang>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </AppThemeWithLang>,
  );
  return { ...view, router };
};
