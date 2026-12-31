import { useEffect, useMemo, useRef, useState } from "react";

import { Magnitude } from "../components/badges";
import { Dot, Panel, Segmented } from "../components/controls";
import { PageHeader } from "../components/Layout";
import { MapView, type MapPoint } from "../components/MapView";
import { EmptyBlock, QueryView } from "../components/states";
import type { Quake } from "../lib/api";
import { MAGNITUDE_BANDS, cssVar, magnitudeBand, magnitudeRadius } from "../lib/bands";
import { formatDateTime, formatNumber } from "../lib/format";
import { usePreferences } from "../lib/preferences";
import { useQuakes } from "../lib/queries";

// Türkiye and its surroundings, as covered by the AFAD catalogue.
const BOUNDS: [[number, number], [number, number]] = [
  [24.5, 34.5],
  [45.5, 42.5],
];

export function Quakes() {
  const { t, lang, resolvedTheme } = usePreferences();
  const [days, setDays] = useState(1);
  const [minMag, setMinMag] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const quakes = useQuakes(days, minMag);

  const points = useMemo<MapPoint[]>(
    () =>
      (quakes.data?.items ?? []).map((q) => ({
        id: q.id,
        longitude: q.longitude,
        latitude: q.latitude,
        color: cssVar(magnitudeBand(q.magnitude).token),
        radius: magnitudeRadius(q.magnitude),
        order: q.magnitude,
      })),
    // Colours come from CSS variables, which change with the theme.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [quakes.data, resolvedTheme],
  );

  return (
    <>
      <PageHeader title={t("quakes.title")} lead={t("quakes.lead")} />

      <div className="toolbar">
        <Segmented
          label={t("quakes.window")}
          value={days}
          onChange={setDays}
          options={[
            { value: 1, label: t("quakes.window.24h") },
            { value: 7, label: t("quakes.window.7d") },
            { value: 30, label: t("quakes.window.30d") },
          ]}
        />
        <Segmented
          label={t("quakes.minMag")}
          value={minMag ?? 0}
          onChange={(v) => setMinMag(v === 0 ? null : v)}
          options={[
            { value: 0, label: t("quakes.minMag.all") },
            { value: 2, label: "2+" },
            { value: 3, label: "3+" },
            { value: 4, label: "4+" },
          ]}
        />
      </div>

      <div className="split">
        <Panel className="split__map">
          <MapView
            points={points}
            bounds={BOUNDS}
            selectedId={selected}
            onSelect={setSelected}
            label={t("quakes.map")}
            height={460}
          />
          <div className="legend" aria-label={t("quakes.legend")}>
            <span className="faint">{t("quakes.legend")}</span>
            {MAGNITUDE_BANDS.map((band) => (
              <span key={band.label} className="legend__item">
                <Dot color={`var(${band.token})`} />
                {band.label}
              </span>
            ))}
          </div>
        </Panel>

        <Panel
          className="split__list"
          title={quakes.data ? t("quakes.count", { count: quakes.data.items.length }) : undefined}
        >
          <QueryView query={quakes} rows={8}>
            {(page) =>
              page.items.length === 0 ? (
                <EmptyBlock />
              ) : (
                <>
                  {page.next_offset !== null && (
                    <p className="note">{t("quakes.truncated", { count: page.items.length })}</p>
                  )}
                  <QuakeTable
                    quakes={page.items}
                    selected={selected}
                    onSelect={setSelected}
                    lang={lang}
                  />
                  <p className="faint note">{t("time.trt")}</p>
                </>
              )
            }
          </QueryView>
        </Panel>
      </div>
    </>
  );
}

function QuakeTable({
  quakes,
  selected,
  onSelect,
  lang,
}: {
  quakes: Quake[];
  selected: number | null;
  onSelect: (id: number) => void;
  lang: "tr" | "en";
}) {
  const { t } = usePreferences();
  const rows = useRef(new Map<number, HTMLTableRowElement>());
  useEffect(() => {
    if (selected !== null) rows.current.get(selected)?.scrollIntoView({ block: "nearest" });
  }, [selected]);
  return (
    <div className="table-scroll table-scroll--tall">
      <table className="table table--interactive">
        <thead>
          <tr>
            <th scope="col">{t("quakes.col.time")}</th>
            <th scope="col" className="align-end">
              {t("quakes.col.mag")}
            </th>
            <th scope="col" className="align-end hide-narrow">
              {t("quakes.col.depth")}
            </th>
            <th scope="col">{t("quakes.col.place")}</th>
          </tr>
        </thead>
        <tbody>
          {quakes.map((q) => (
            <tr
              key={q.id}
              ref={(row) => {
                if (row) rows.current.set(q.id, row);
                else rows.current.delete(q.id);
              }}
              aria-selected={q.id === selected}
              className={q.id === selected ? "is-selected" : undefined}
            >
              <td className="num">
                <button type="button" className="row-button" onClick={() => onSelect(q.id)}>
                  {formatDateTime(q.occurred_at, lang)}
                </button>
              </td>
              <td className="align-end">
                <Magnitude value={q.magnitude} />
              </td>
              <td className="num align-end hide-narrow muted">
                {t("quakes.km", { value: formatNumber(q.depth_km, lang, 1) })}
              </td>
              <td>{q.location}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
