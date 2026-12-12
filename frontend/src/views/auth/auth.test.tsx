// copied from controlfreak@f0ef543: frontend/src/views/auth/auth.test.tsx, then owned here
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";

import { ApiError } from "../../api/client";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
import * as authApi from "../../api/auth";
import { AuthProvider } from "./AuthProvider";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import LoginMain from "./LoginMain";

const mockGet = vi.mocked(authApi.getSession);
const mockLogin = vi.mocked(authApi.login);
const ANON = { authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" };

function renderLogin(path = "/login?next=/projects") {
  mockGet.mockResolvedValue(ANON);
  const router = createMemoryRouter(
    [
      { path: "/login", element: <LoginMain /> },
      { path: "/projects", element: <div>Projects screen</div> },
      { path: "/", element: <div>Home screen</div> },
    ],
    { initialEntries: [path] },
  );
  render(<AuthProvider><RouterProvider router={router} /></AuthProvider>);
  return router;
}

describe("Login", () => {
  it("logs in and navigates to ?next=", async () => {
    mockLogin.mockResolvedValue({ authenticated: true, username: "ada", is_staff: true, instance: null, station: "pc1", main_url: "" });
    const router = renderLogin();
    await userEvent.type(screen.getByTestId("login-username"), "ada");
    await userEvent.type(screen.getByTestId("login-password"), "secret");
    await userEvent.click(screen.getByTestId("login-submit"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects"));
    expect(mockLogin).toHaveBeenCalledWith("ada", "secret");
  });

  it("shows the server error on wrong credentials", async () => {
    mockLogin.mockRejectedValue(new ApiError(400, "invalid username or password"));
    renderLogin();
    await userEvent.type(screen.getByTestId("login-username"), "ada");
    await userEvent.type(screen.getByTestId("login-password"), "wrong");
    await userEvent.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId("login-error")).toHaveTextContent("invalid username or password");
  });
});

describe("header account menu", () => {
  it("shows the user and signs out", async () => {
    const { DefaultLayout } = await import("../main/Layout");
    vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "ada", is_staff: true, instance: null, station: "pc1", main_url: "" });
    vi.mocked(authApi.logout).mockResolvedValue(undefined);
    const router = createMemoryRouter([{ path: "/", element: <DefaultLayout />, children: [{ index: true, element: <div>Home</div> }] }], { initialEntries: ["/"] });
    render(<AppThemeWithLang><AuthProvider><RouterProvider router={router} /></AuthProvider></AppThemeWithLang>);
    expect(await screen.findByTestId("layout-account-button")).toHaveTextContent("ada");
    await userEvent.click(screen.getByTestId("layout-account-button"));
    await userEvent.click(await screen.findByTestId("layout-account-menu-sign-out"));
    expect(authApi.logout).toHaveBeenCalled();
    expect(await screen.findByTestId("layout-sign-in")).toBeInTheDocument();
  });

  it("shows sign-in when anonymous", async () => {
    const { DefaultLayout } = await import("../main/Layout");
    vi.mocked(authApi.getSession).mockResolvedValue(ANON);
    const router = createMemoryRouter([{ path: "/", element: <DefaultLayout />, children: [{ index: true, element: <div>Home</div> }] }], { initialEntries: ["/"] });
    render(<AppThemeWithLang><AuthProvider><RouterProvider router={router} /></AuthProvider></AppThemeWithLang>);
    expect(await screen.findByTestId("layout-sign-in")).toBeInTheDocument();
  });
});
