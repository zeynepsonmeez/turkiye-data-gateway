// @vitest-environment jsdom
/**
 * The account flows on the API page, rendered as a user sees them: signing in, a wrong
 * password, creating a key that is shown once, and an expired session. The API is a
 * fake `fetch` that answers the way the backend does.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { PreferencesProvider } from "../lib/preferences";
import { SessionProvider } from "../lib/session";
import { Api } from "./Api";

type Route = (init: RequestInit) => { status: number; body?: unknown; headers?: Record<string, string> };

const USER = { id: 1, email: "ada@example.com", created_at: "2027-01-01T10:00:00Z", active_api_keys: 0, max_api_keys: 10, limits: {} };
const SESSION_KEY = "tdg.session";

function fakeApi(routes: Record<string, Route>) {
  const calls: { method: string; path: string; headers: Headers; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      calls.push({
        method,
        path,
        headers: new Headers(init.headers),
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      });
      const route = routes[`${method} ${path}`];
      const answer = route ? route(init) : { status: 404, body: { detail: "not found" } };
      return new Response(answer.status === 204 ? null : JSON.stringify(answer.body ?? null), {
        status: answer.status,
        headers: { "Content-Type": "application/json", ...answer.headers },
      });
    }),
  );
  return calls;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PreferencesProvider>
        <SessionProvider>
          <MemoryRouter>
            <Api />
          </MemoryRouter>
        </SessionProvider>
      </PreferencesProvider>
    </QueryClientProvider>,
  );
}

function signedIn(token = "tdgs_existing") {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify({ token, expiresAt: "2999-01-01T00:00:00Z" }));
}

beforeEach(() => {
  localStorage.setItem("lang", "en");
  sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("signing in", () => {
  it("exchanges the password for a session and shows the account", async () => {
    const calls = fakeApi({
      "POST /v1/auth/login": () => ({
        status: 200,
        body: { access_token: "tdgs_new", token_type: "bearer", expires_at: "2999-01-01T00:00:00Z" },
      }),
      "GET /v1/me": () => ({ status: 200, body: USER }),
      "GET /v1/me/keys": () => ({ status: 200, body: [] }),
    });
    const user = userEvent.setup();
    const { container } = renderPage();

    await user.type(screen.getByLabelText("E-mail"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(container.querySelector<HTMLButtonElement>("form button[type=submit]")!);

    expect(await screen.findByText("Signed in as ada@example.com")).toBeTruthy();
    const login = calls.find((c) => c.path === "/v1/auth/login")!;
    expect(login.body).toEqual({ email: "ada@example.com", password: "correct horse battery staple" });
    // The account is then read with the session, in a header, never in the URL.
    const me = calls.find((c) => c.path === "/v1/me")!;
    expect(me.headers.get("Authorization")).toBe("Bearer tdgs_new");
    expect(JSON.parse(sessionStorage.getItem(SESSION_KEY)!).token).toBe("tdgs_new");
  });

  it("shows the server's message for a wrong password and stores nothing", async () => {
    fakeApi({
      "POST /v1/auth/login": () => ({ status: 401, body: { status: 401, detail: "incorrect e-mail or password" } }),
    });
    const user = userEvent.setup();
    const { container } = renderPage();

    await user.type(screen.getByLabelText("E-mail"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong password here");
    await user.click(container.querySelector<HTMLButtonElement>("form button[type=submit]")!);

    expect((await screen.findByRole("alert")).textContent).toBe("incorrect e-mail or password");
    expect(sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("keeps the submit button disabled until both fields are filled", async () => {
    fakeApi({});
    const user = userEvent.setup();
    const { container } = renderPage();
    const submit = container.querySelector<HTMLButtonElement>("form button[type=submit]")!;

    expect(submit.disabled).toBe(true);
    await user.type(screen.getByLabelText("E-mail"), "ada@example.com");
    expect(submit.disabled).toBe(true);
    await user.type(screen.getByLabelText("Password"), "x");
    expect(submit.disabled).toBe(false);
  });
});

describe("API keys", () => {
  it("shows a new key once, with the warning, until it is dismissed", async () => {
    signedIn();
    const created = {
      id: 7, name: "laptop", prefix: "ab12cd34", key: "tdg_ab12cd34_secret",
      created_at: "2027-01-01T10:00:00Z", last_used_at: null, revoked_at: null,
    };
    const calls = fakeApi({
      "GET /v1/me": () => ({ status: 200, body: USER }),
      "GET /v1/me/keys": () => ({ status: 200, body: [] }),
      "POST /v1/me/keys": () => ({ status: 201, body: created }),
    });
    const user = userEvent.setup();
    renderPage();

    await user.type(await screen.findByLabelText("Name"), "laptop");
    await user.click(screen.getByRole("button", { name: "Create key" }));

    const shown = await screen.findByText("tdg_ab12cd34_secret");
    const notice = shown.closest("[role=status]") as HTMLElement;
    expect(within(notice).getByText(/cannot be shown again/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST" && c.path === "/v1/me/keys")!.body).toEqual({ name: "laptop" });

    await user.click(within(notice).getByRole("button", { name: "I have stored it" }));
    await waitFor(() => expect(screen.queryByText("tdg_ab12cd34_secret")).toBeNull());
  });

  it("shows the cap as the server states it when a key is refused", async () => {
    signedIn();
    fakeApi({
      "GET /v1/me": () => ({ status: 200, body: { ...USER, active_api_keys: 10 } }),
      "GET /v1/me/keys": () => ({ status: 200, body: [] }),
      "POST /v1/me/keys": () => ({ status: 409, body: { status: 409, detail: "at most 10 active keys; revoke one first" } }),
    });
    const user = userEvent.setup();
    renderPage();

    await user.type(await screen.findByLabelText("Name"), "one more");
    await user.click(screen.getByRole("button", { name: "Create key" }));

    expect((await screen.findByRole("alert")).textContent).toBe("at most 10 active keys; revoke one first");
  });
});

describe("an expired session", () => {
  it("is dropped, and the sign-in form comes back", async () => {
    signedIn("tdgs_expired");
    fakeApi({
      "GET /v1/me": () => ({ status: 401, body: { status: 401, detail: "session expired or revoked" } }),
      "GET /v1/me/keys": () => ({ status: 401, body: { status: 401, detail: "session expired or revoked" } }),
    });
    renderPage();

    expect(await screen.findByLabelText("Password")).toBeTruthy();
    expect(sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });
});
