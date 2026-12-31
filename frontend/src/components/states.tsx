import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { ApiError } from "../lib/api";
import { usePreferences } from "../lib/preferences";

export function Skeleton({ height = 16, width = "100%" }: { height?: number; width?: string }) {
  return <span className="skeleton" style={{ height, width }} aria-hidden="true" />;
}

export function LoadingBlock({ rows = 4 }: { rows?: number }) {
  const { t } = usePreferences();
  return (
    <div className="loading-block" role="status">
      <span className="visually-hidden">{t("state.loading")}</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} width={`${100 - ((i * 17) % 40)}%`} />
      ))}
    </div>
  );
}

export function ErrorBlock({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = usePreferences();
  const message =
    error instanceof ApiError && error.status === 429
      ? t("state.rateLimited", { seconds: error.retryAfter ?? 60 })
      : t("state.error");
  return (
    <div className="error-block" role="alert">
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="button button--secondary" onClick={onRetry}>
          {t("state.retry")}
        </button>
      )}
    </div>
  );
}

export function EmptyBlock({ children }: { children?: ReactNode }) {
  const { t } = usePreferences();
  return <p className="empty-block">{children ?? t("state.empty")}</p>;
}

/** Renders loading and error states for a query, and its data once it is there. */
export function QueryView<T>({
  query,
  rows,
  children,
}: {
  query: UseQueryResult<T>;
  rows?: number;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <LoadingBlock rows={rows} />;
  if (query.isError) return <ErrorBlock error={query.error} onRetry={() => query.refetch()} />;
  return <>{children(query.data)}</>;
}
