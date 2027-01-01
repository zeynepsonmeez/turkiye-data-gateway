import { useEffect, useMemo, useState } from "react";

import { AqiValue } from "../components/badges";
import { Dot, Panel } from "../components/controls";
import { PageHeader } from "../components/Layout";
import { LineChart } from "../components/LineChart";
import { MapView, type MapPoint } from "../components/MapView";
import { EmptyBlock, QueryView } from "../components/states";
import type { AirReading, AirStation } from "../lib/api";
import { AQI_CATEGORIES, AQI_TOKEN, cssVar } from "../lib/bands";
import { formatDateTime, formatNumber, formatTime } from "../lib/format";
import type { MessageKey } from "../lib/messages";
import { usePreferences } from "../lib/preferences";
import { useAirReadings, useAirStations } from "../lib/queries";

const ISTANBUL: [[number, number], [number, number]] = [
  [28.0, 40.8],
  [29.6, 41.3],
];

function byAqi(a: AirStation, b: AirStation): number {
  return (b.latest?.aqi ?? -1) - (a.latest?.aqi ?? -1) || a.name.localeCompare(b.name);
}

export function Air() {
  const { t, lang, resolvedTheme } = usePreferences();
  const stations = useAirStations();
  const [selected, setSelected] = useState<number | null>(null);

  // Preselect the station with the highest AQI once data arrives.
  useEffect(() => {
    if (selected === null && stations.data?.length) {
      setSelected([...stations.data].sort(byAqi)[0]!.id);
    }
  }, [stations.data, selected]);

  const points = useMemo<MapPoint[]>(
    () =>
      (stations.data ?? []).map((s) => ({
        id: s.id,
        longitude: s.longitude,
        latitude: s.latitude,
        color: s.latest?.category ? cssVar(AQI_TOKEN[s.latest.category]) : cssVar("--text-3"),
        radius: 8,
        order: s.latest?.aqi ?? 0,
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [stations.data, resolvedTheme],
  );

  return (
    <>
      <PageHeader title={t("air.title")} lead={t("air.lead")} />
      <div className="split">
        <Panel className="split__map">
          <MapView
            points={points}
            bounds={ISTANBUL}
            selectedId={selected}
            onSelect={setSelected}
            label={t("air.map")}
            height={420}
          />
          <div className="legend">
            {AQI_CATEGORIES.slice(0, 5).map((c) => (
              <span key={c} className="legend__item">
                <Dot color={`var(${AQI_TOKEN[c]})`} />
                {t(`aqi.${c}` as MessageKey)}
              </span>
            ))}
          </div>
        </Panel>

        <Panel className="split__list" title={t("air.col.station")}>
          <QueryView query={stations} rows={10}>
            {(data) =>
              data.length === 0 ? (
                <EmptyBlock>{t("air.noStations")}</EmptyBlock>
              ) : (
                <div className="table-scroll table-scroll--tall">
                  <table className="table table--interactive">
                    <thead>
                      <tr>
                        <th scope="col">{t("air.col.station")}</th>
                        <th scope="col">{t("air.col.aqi")}</th>
                        <th scope="col" className="hide-narrow">
                          {t("air.col.pollutant")}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...data].sort(byAqi).map((s) => (
                        <tr
                          key={s.id}
                          aria-selected={s.id === selected}
                          className={s.id === selected ? "is-selected" : undefined}
                        >
                          <th scope="row">
                            <button type="button" className="row-button" onClick={() => setSelected(s.id)}>
                              {s.name}
                            </button>
                          </th>
                          <td>
                            {s.latest ? (
                              <AqiValue aqi={s.latest.aqi} category={s.latest.category} />
                            ) : (
                              <span className="faint">{t("air.noReading")}</span>
                            )}
                          </td>
                          <td className="hide-narrow muted">{s.latest?.dominant_pollutant ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            }
          </QueryView>
        </Panel>
      </div>

      <StationDetail stationId={selected} lang={lang} />
    </>
  );
}

const POLLUTANTS: (keyof AirReading)[] = ["pm10", "no2", "o3", "so2", "co"];
const POLLUTANT_LABEL: Record<string, string> = {
  pm10: "PM10",
  no2: "NO₂",
  o3: "O₃",
  so2: "SO₂",
  co: "CO",
};

function StationDetail({ stationId, lang }: { stationId: number | null; lang: "tr" | "en" }) {
  const { t } = usePreferences();
  const readings = useAirReadings(stationId);

  if (stationId === null) {
    return (
      <Panel>
        <EmptyBlock>{t("air.select")}</EmptyBlock>
      </Panel>
    );
  }

  return (
    <Panel title={readings.data ? t("air.chart.title", { station: readings.data.station.name }) : undefined}>
      <QueryView query={readings} rows={6}>
        {(data) => {
          const latest = data.station.latest;
          const points = data.items
            .filter((r) => r.aqi !== null)
            .map((r) => ({ t: Date.parse(r.measured_at), v: r.aqi! }));
          return (
            <div className="detail-grid">
              <div>
                {points.length >= 2 ? (
                  <LineChart
                    points={points}
                    yMin={0}
                    formatValue={(v) => formatNumber(v, lang, 0)}
                    formatTime={(ms) => formatTime(new Date(ms).toISOString(), lang)}
                    summary={t("air.chart.title", { station: data.station.name })}
                    color="var(--text-2)"
                  />
                ) : (
                  <EmptyBlock>{t("air.chart.empty")}</EmptyBlock>
                )}
                <p className="faint note">{t("time.trt")}</p>
              </div>
              <div>
                <h3 className="detail-grid__heading">{t("air.pollutants")}</h3>
                {latest ? (
                  <>
                    <dl className="stats stats--stacked">
                      {POLLUTANTS.map((key) => (
                        <div key={key}>
                          <dt>{POLLUTANT_LABEL[key]}</dt>
                          <dd className="num">
                            {latest[key] === null ? "—" : formatNumber(latest[key] as number, lang, 1)}
                          </dd>
                        </div>
                      ))}
                    </dl>
                    <p className="faint note">
                      {t("air.col.measured")}: {formatDateTime(latest.measured_at, lang)}
                    </p>
                  </>
                ) : (
                  <EmptyBlock>{t("air.noReading")}</EmptyBlock>
                )}
              </div>
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}
