import { NavLink, Outlet } from "react-router";

import type { Lang } from "../lib/format";
import type { MessageKey } from "../lib/messages";
import { usePreferences, type ThemeChoice } from "../lib/preferences";
import { RouteErrorBoundary } from "./ErrorBoundary";

const NAV: { to: string; key: MessageKey; end?: boolean }[] = [
  { to: "/", key: "nav.overview", end: true },
  { to: "/quakes", key: "nav.quakes" },
  { to: "/fx", key: "nav.fx" },
  { to: "/air", key: "nav.air" },
  { to: "/sources", key: "nav.status" },
  { to: "/api", key: "nav.developers" },
];

const THEMES: ThemeChoice[] = ["system", "light", "dark"];

export function Layout() {
  const { t, lang, setLang, theme, setTheme } = usePreferences();

  return (
    <>
      <a className="skip-link" href="#main">
        {t("skip")}
      </a>
      <header className="site-header">
        <div className="site-header__inner">
          <NavLink to="/" className="wordmark" end>
            <svg aria-hidden="true" viewBox="0 0 32 32" width="22" height="22">
              <rect width="32" height="32" rx="6" fill="currentColor" />
              <path
                d="M8 20h4l3-9 3 13 3-8 2 4h3"
                fill="none"
                stroke="var(--bg)"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span>{t("app.name")}</span>
          </NavLink>

          <div className="site-header__controls">
            <label className="select-compact">
              <span className="visually-hidden">{t("lang.label")}</span>
              <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
                <option value="tr">TR</option>
                <option value="en">EN</option>
              </select>
            </label>
            <label className="select-compact">
              <span className="visually-hidden">{t("theme.label")}</span>
              <select value={theme} onChange={(e) => setTheme(e.target.value as ThemeChoice)}>
                {THEMES.map((value) => (
                  <option key={value} value={value}>
                    {t(`theme.${value}` as MessageKey)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        <nav className="site-nav" aria-label={t("nav.main")}>
          <ul>
            {NAV.map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.end}>
                  {t(item.key)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>

      <main id="main" className="page" tabIndex={-1}>
        <RouteErrorBoundary>
          <Outlet />
        </RouteErrorBoundary>
      </main>

      <footer className="site-footer">
        <p>{t("footer.data")}</p>
        <p>
          <a href="https://github.com/zeynepsonmeez/turkiye-data-gateway">{t("footer.code")}</a>
        </p>
      </footer>
    </>
  );
}

export function PageHeader({ title, lead }: { title: string; lead: string }) {
  return (
    <div className="page-header">
      <h1>{title}</h1>
      <p className="muted">{lead}</p>
    </div>
  );
}
