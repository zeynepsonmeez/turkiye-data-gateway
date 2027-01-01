import { Suspense, lazy, useEffect, useRef } from "react";
import { Link, Route, Routes, useLocation } from "react-router";

import { Layout, PageHeader } from "./components/Layout";
import { LoadingBlock } from "./components/states";
import type { MessageKey } from "./lib/messages";
import { usePreferences } from "./lib/preferences";
import { Api } from "./pages/Api";
import { Fx } from "./pages/Fx";
import { Overview } from "./pages/Overview";
import { Sources } from "./pages/Sources";

// The map pages pull in MapLibre (~290 kB gzipped); load them, and it, only when visited.
const Quakes = lazy(() => import("./pages/Quakes").then((m) => ({ default: m.Quakes })));
const Air = lazy(() => import("./pages/Air").then((m) => ({ default: m.Air })));

const TITLES: Record<string, MessageKey> = {
  "/quakes": "nav.quakes",
  "/fx": "nav.fx",
  "/air": "nav.air",
  "/sources": "nav.status",
  "/api": "nav.developers",
};

/** Page title per route, and focus moved to the content on navigation for screen readers. */
function useRouteAnnouncements() {
  const { pathname } = useLocation();
  const { t } = usePreferences();
  useEffect(() => {
    const key = TITLES[pathname];
    document.title = key ? `${t(key)} · ${t("app.name")}` : t("app.name");
  }, [pathname, t]);
  // On navigation only, not on the first load: there the skip link and the navigation
  // must come first when a keyboard user presses Tab.
  // Comparing with the previous path, rather than a first-render flag, also holds when
  // StrictMode runs the effect twice.
  const previous = useRef(pathname);
  useEffect(() => {
    if (previous.current === pathname) return;
    previous.current = pathname;
    document.getElementById("main")?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [pathname]);
}

function NotFound() {
  const { t } = usePreferences();
  return (
    <>
      <PageHeader title="404" lead={t("notFound.lead")} />
      <Link to="/">← {t("notFound.home")}</Link>
    </>
  );
}

export function App() {
  useRouteAnnouncements();
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route
          path="quakes"
          element={
            <Suspense fallback={<LoadingBlock rows={6} />}>
              <Quakes />
            </Suspense>
          }
        />
        <Route path="fx" element={<Fx />} />
        <Route
          path="air"
          element={
            <Suspense fallback={<LoadingBlock rows={6} />}>
              <Air />
            </Suspense>
          }
        />
        <Route path="sources" element={<Sources />} />
        <Route path="api" element={<Api />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
