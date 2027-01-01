import { Component, type ErrorInfo, type ReactNode } from "react";
import { useLocation } from "react-router";

import { isChunkLoadError } from "../lib/errors";
import { usePreferences } from "../lib/preferences";

type Labels = { failed: string; updated: string; reload: string };

class PageErrorBoundary extends Component<
  { labels: Labels; children: ReactNode },
  { error: unknown }
> {
  state = { error: null as unknown };

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("page failed to render", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (error === null) return this.props.children;
    const { labels } = this.props;
    return (
      <div className="error-block" role="alert">
        <p>{isChunkLoadError(error) ? labels.updated : labels.failed}</p>
        <button
          type="button"
          className="button button--secondary"
          onClick={() => window.location.reload()}
        >
          {labels.reload}
        </button>
      </div>
    );
  }
}

/**
 * Keeps a failing page from blanking the whole app: the header and navigation stay,
 * and the page area offers a reload. Keyed by path, so navigating away clears the error.
 */
export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const { t } = usePreferences();
  const labels = { failed: t("error.page"), updated: t("error.updated"), reload: t("error.reload") };
  return (
    <PageErrorBoundary key={pathname} labels={labels}>
      {children}
    </PageErrorBoundary>
  );
}
