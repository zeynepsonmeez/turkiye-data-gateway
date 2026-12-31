import { useMemo, useState } from "react";

import { Panel, Segmented } from "../components/controls";
import { PageHeader } from "../components/Layout";
import { LineChart } from "../components/LineChart";
import { EmptyBlock, QueryView } from "../components/states";
import type { FxRate } from "../lib/api";
import { currencyName } from "../lib/currencies";
import {
  changeDirection,
  formatDay,
  formatNumber,
  formatRate,
  formatSignedPercent,
  percentChange,
} from "../lib/format";
import { usePreferences } from "../lib/preferences";
import { useFxBulletin, useFxHistory, usePreviousFxBulletin } from "../lib/queries";

// Shown first, in this order; the rest follow alphabetically.
const PRIORITY = ["USD", "EUR", "GBP", "CHF", "JPY"];

function sortRates(rates: FxRate[]): FxRate[] {
  const rank = (code: string) => {
    const i = PRIORITY.indexOf(code);
    return i === -1 ? PRIORITY.length : i;
  };
  return [...rates].sort(
    (a, b) => rank(a.currency_code) - rank(b.currency_code) || a.currency_code.localeCompare(b.currency_code),
  );
}

export function Fx() {
  const { t, lang } = usePreferences();
  const [code, setCode] = useState("USD");
  const bulletin = useFxBulletin();
  const previous = usePreviousFxBulletin(bulletin.data?.bulletin_date);
  const previousByCode = useMemo(
    () => new Map(previous.data?.rates.map((r) => [r.currency_code, r]) ?? []),
    [previous.data],
  );

  return (
    <>
      <PageHeader title={t("fx.title")} lead={t("fx.lead")} />
      <div className="split split--fx">
        <Panel
          className="split__list"
          title={
            bulletin.data
              ? t("overview.fx.bulletin", { date: formatDay(bulletin.data.bulletin_date, lang) })
              : t("fx.title")
          }
        >
          <QueryView query={bulletin} rows={10}>
            {(data) => (
              <>
                <div className="table-scroll">
                  <table className="table table--interactive">
                    <thead>
                      <tr>
                        <th scope="col">{t("fx.col.currency")}</th>
                        <th scope="col" className="align-end">
                          {t("fx.col.buying")}
                        </th>
                        <th scope="col" className="align-end">
                          {t("fx.col.selling")}
                        </th>
                        <th scope="col" className="align-end">
                          {t("fx.col.change")}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {sortRates(data.rates).map((rate) => {
                        const before = previousByCode.get(rate.currency_code);
                        const delta =
                          rate.forex_selling && before?.forex_selling
                            ? percentChange(Number(rate.forex_selling), Number(before.forex_selling))
                            : null;
                        const isSelected = rate.currency_code === code;
                        return (
                          <tr
                            key={rate.currency_code}
                            aria-selected={isSelected}
                            className={isSelected ? "is-selected" : undefined}
                          >
                            <th scope="row">
                              <button
                                type="button"
                                className="row-button currency"
                                onClick={() => setCode(rate.currency_code)}
                              >
                                <span className="currency__code">{rate.currency_code}</span>
                                <span className="currency__name">
                                  {rate.unit > 1 ? `${rate.unit} · ` : ""}
                                  {currencyName(rate.currency_code, rate.name_tr, rate.name_en, lang)}
                                </span>
                              </button>
                            </th>
                            <td className="num align-end">{formatRate(rate.forex_buying, lang)}</td>
                            <td className="num align-end">{formatRate(rate.forex_selling, lang)}</td>
                            <td className="num align-end">
                              {delta === null ? (
                                <span className="faint">—</span>
                              ) : (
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
                </div>
                <p className="faint note">{t("fx.change.note")}</p>
              </>
            )}
          </QueryView>
        </Panel>

        <FxChart code={code} />
      </div>
    </>
  );
}

const RANGES = [
  { days: 31, key: "fx.range.1m" },
  { days: 92, key: "fx.range.3m" },
  { days: 366, key: "fx.range.1y" },
] as const;

function FxChart({ code }: { code: string }) {
  const { t, lang } = usePreferences();
  const [days, setDays] = useState<number>(92);
  const history = useFxHistory(code, days);

  return (
    <Panel
      className="split__detail"
      title={t("fx.chart.title", { code })}
      actions={
        <Segmented
          label={t("fx.range")}
          value={days}
          onChange={setDays}
          options={RANGES.map((r) => ({ value: r.days, label: t(r.key) }))}
        />
      }
    >
      <QueryView query={history} rows={6}>
        {(data) => {
          const points = data.items
            .filter((p) => p.forex_selling !== null)
            .map((p) => ({ t: Date.parse(`${p.bulletin_date}T12:00:00Z`), v: Number(p.forex_selling) }));
          if (points.length < 2) return <EmptyBlock>{t("fx.chart.empty")}</EmptyBlock>;
          const values = points.map((p) => p.v);
          const min = Math.min(...values);
          const max = Math.max(...values);
          const last = values[values.length - 1]!;
          const day = (ms: number) => formatDay(new Date(ms).toISOString().slice(0, 10), lang, false);
          const fmt = (v: number) => formatNumber(v, lang, v >= 100 ? 2 : 4);
          // Axis labels need fewer digits than the readout to stay legible.
          const axis = (v: number) => formatNumber(v, lang, max - min >= 1 ? 2 : 3);
          return (
            <>
              <dl className="stats">
                <div>
                  <dt>{t("fx.last")}</dt>
                  <dd className="num">{fmt(last)}</dd>
                </div>
                <div>
                  <dt>{t("fx.min")}</dt>
                  <dd className="num">{fmt(min)}</dd>
                </div>
                <div>
                  <dt>{t("fx.max")}</dt>
                  <dd className="num">{fmt(max)}</dd>
                </div>
                <div>
                  <dt>{t("fx.col.change")}</dt>
                  <dd className="num">{formatSignedPercent(percentChange(last, values[0]!), lang)}</dd>
                </div>
              </dl>
              <LineChart
                points={points}
                formatValue={fmt}
                formatAxis={axis}
                formatTime={day}
                summary={`${t("fx.chart.title", { code })}: ${t("fx.min")} ${fmt(min)}, ${t("fx.max")} ${fmt(max)}, ${t("fx.last")} ${fmt(last)}`}
              />
              <p className="faint note">
                {t("fx.perUnit", { unit: data.unit ?? 1, code })} · {t("source")}: TCMB
              </p>
            </>
          );
        }}
      </QueryView>
    </Panel>
  );
}
