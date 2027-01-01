import { Link } from "react-router";

import { AqiValue, HealthBadge, Magnitude } from "../components/badges";
import { Panel } from "../components/controls";
import { EmptyBlock, QueryView } from "../components/states";
import type { FxRate } from "../lib/api";
import {
  changeDirection,
  formatDateTime,
  formatDay,
  formatRate,
  formatSignedPercent,
  percentChange,
} from "../lib/format";
import { sourceTitle } from "../lib/messages";
import { usePreferences } from "../lib/preferences";
import {
  useAirStations,
  useFxBulletin,
  usePreviousFxBulletin,
  useQuakes,
  useSources,
} from "../lib/queries";

const HEADLINE_CURRENCIES = ["USD", "EUR", "GBP"];

export function Overview() {
  const { t } = usePreferences();
  return (
    <>
      <div className="page-header page-header--hero">
        <h1>{t("app.name")}</h1>
        <p className="muted">{t("app.tagline")}</p>
      </div>
      <div className="grid grid--overview">
        <QuakesSummary />
        <FxSummary />
        <AirSummary />
        <SourcesSummary />
      </div>
    </>
  );
}

function OpenLink({ to }: { to: string }) {
  const { t } = usePreferences();
  return (
    <Link to={to} className="panel__link">
      {t("overview.open")} <span aria-hidden="true">→</span>
    </Link>
  );
}

function QuakesSummary() {
  const { t, lang } = usePreferences();
  const quakes = useQuakes(1, null);
  return (
    <Panel title={t("overview.quakes")} actions={<OpenLink to="/quakes" />}>
      <QueryView query={quakes}>
        {(page) => {
          if (page.items.length === 0) return <EmptyBlock>{t("overview.quakes.none")}</EmptyBlock>;
          const largest = page.items.reduce((a, b) => (b.magnitude > a.magnitude ? b : a));
          return (
            <div className="summary">
              <p className="summary__figure num">
                {t("overview.quakes.count", { count: page.items.length })}
              </p>
              <dl className="summary__detail">
                <dt>{t("overview.quakes.largest")}</dt>
                <dd>
                  <Magnitude value={largest.magnitude} /> {largest.location}
                  <span className="faint"> · {formatDateTime(largest.occurred_at, lang)}</span>
                </dd>
              </dl>
              <ul className="mini-list">
                {page.items.slice(0, 4).map((q) => (
                  <li key={q.id}>
                    <Magnitude value={q.magnitude} />
                    <span className="mini-list__text">{q.location}</span>
                    <span className="faint num">{formatDateTime(q.occurred_at, lang)}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}

function change(current: FxRate | undefined, previous: FxRate | undefined): number | null {
  if (!current?.forex_selling || !previous?.forex_selling) return null;
  return percentChange(Number(current.forex_selling), Number(previous.forex_selling));
}

function FxSummary() {
  const { t, lang } = usePreferences();
  const bulletin = useFxBulletin();
  const previous = usePreviousFxBulletin(bulletin.data?.bulletin_date);
  return (
    <Panel title={t("overview.fx")} actions={<OpenLink to="/fx" />}>
      <QueryView query={bulletin}>
        {(data) => {
          const rates = HEADLINE_CURRENCIES.map((code) =>
            data.rates.find((r) => r.currency_code === code),
          ).filter((r): r is FxRate => Boolean(r));
          return (
            <div className="summary">
              <table className="table table--compact">
                <tbody>
                  {rates.map((rate) => {
                    const delta = change(
                      rate,
                      previous.data?.rates.find((r) => r.currency_code === rate.currency_code),
                    );
                    return (
                      <tr key={rate.currency_code}>
                        <th scope="row">{rate.currency_code}</th>
                        <td className="num align-end">{formatRate(rate.forex_selling, lang)}</td>
                        <td className="num align-end">
                          {delta !== null && (
                            <span className={changeDirection(delta)}>
                              {formatSignedPercent(delta, lang)}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="faint">
                {t("overview.fx.bulletin", { date: formatDay(data.bulletin_date, lang) })}
              </p>
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}

function AirSummary() {
  const { t, lang } = usePreferences();
  const stations = useAirStations();
  return (
    <Panel title={t("overview.air")} actions={<OpenLink to="/air" />}>
      <QueryView query={stations}>
        {(data) => {
          const reporting = data.filter((s) => s.latest?.aqi != null);
          const worst = reporting.reduce<(typeof reporting)[number] | undefined>(
            (a, b) => (!a || (b.latest?.aqi ?? 0) > (a.latest?.aqi ?? 0) ? b : a),
            undefined,
          );
          return (
            <div className="summary">
              {worst?.latest ? (
                <dl className="summary__detail">
                  <dt>{t("overview.air.worst")}</dt>
                  <dd className="summary__stack">
                    <span className="summary__place">{worst.name}</span>
                    <AqiValue aqi={worst.latest.aqi} category={worst.latest.category} />
                    <span className="faint">{formatDateTime(worst.latest.measured_at, lang)}</span>
                  </dd>
                </dl>
              ) : (
                <EmptyBlock>{t("air.noReading")}</EmptyBlock>
              )}
              <p className="faint">
                {t("overview.air.reporting", { count: reporting.length, total: data.length })}
              </p>
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}

function SourcesSummary() {
  const { t, lang } = usePreferences();
  const sources = useSources();
  return (
    <Panel
      className="panel--wide"
      title={t("overview.sources")}
      actions={<OpenLink to="/sources" />}
    >
      <QueryView query={sources}>
        {(data) => (
          <div className="summary">
            <p className="summary__figure">
              {t("overview.sources.healthy", {
                count: data.filter((s) => s.health === "ok").length,
                total: data.length,
              })}
            </p>
            <ul className="mini-list mini-list--columns">
              {data.map((s) => (
                <li key={s.name}>
                  <HealthBadge health={s.health} />
                  <span className="mini-list__text">
                    {sourceTitle(t, s)}
                  </span>
                  <span className="faint num">
                    {s.last_success_at ? formatDateTime(s.last_success_at, lang) : "—"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </QueryView>
    </Panel>
  );
}
