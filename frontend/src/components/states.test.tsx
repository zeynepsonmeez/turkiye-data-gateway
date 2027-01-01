// @vitest-environment jsdom
/** Loading, error and rate-limit states, and the error boundary around every page. */
import { cleanup, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { ApiError } from "../lib/api";
import { PreferencesProvider } from "../lib/preferences";
import { RouteErrorBoundary } from "./ErrorBoundary";
import { ErrorBlock } from "./states";

function inApp(children: ReactNode) {
  return render(
    <PreferencesProvider>
      <MemoryRouter>{children}</MemoryRouter>
    </PreferencesProvider>,
  );
}

function Throws({ error }: { error: Error }): never {
  throw error;
}

beforeEach(() => localStorage.setItem("lang", "en"));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("ErrorBlock", () => {
  it("tells a rate-limited user how long to wait, from Retry-After", () => {
    inApp(<ErrorBlock error={new ApiError(429, "rate limit exceeded", 66)} />);
    expect(screen.getByRole("alert").textContent).toContain("Try again in 66 s");
  });

  it("offers a retry that calls back", async () => {
    const retry = vi.fn();
    inApp(<ErrorBlock error={new Error("network")} onRetry={retry} />);

    expect(screen.getByRole("alert").textContent).toContain("Could not load this data.");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });
});

describe("RouteErrorBoundary", () => {
  it("replaces a page that fails to render with a message and a reload", () => {
    vi.spyOn(console, "error").mockImplementation(() => {}); // React reports the error too
    inApp(
      <RouteErrorBoundary>
        <Throws error={new TypeError("Cannot read properties of undefined")} />
      </RouteErrorBoundary>,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Something went wrong on this page.");
    expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
  });

  it("says a new version is out when a page chunk is gone after a redeploy", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    inApp(
      <RouteErrorBoundary>
        <Throws error={new TypeError("Failed to fetch dynamically imported module: /assets/Quakes-abc.js")} />
      </RouteErrorBoundary>,
    );

    expect(screen.getByRole("alert").textContent).toContain("A new version of the site is available.");
  });

  it("renders the page untouched when nothing fails", () => {
    inApp(
      <RouteErrorBoundary>
        <p>the page</p>
      </RouteErrorBoundary>,
    );
    expect(screen.getByText("the page")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
