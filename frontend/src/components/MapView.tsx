import maplibregl, { type GeoJSONSource, type LngLatBoundsLike } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection, Point } from "geojson";
import { useEffect, useRef } from "react";

import { usePreferences } from "../lib/preferences";

export interface MapPoint {
  id: number;
  longitude: number;
  latitude: number;
  color: string;
  radius: number;
  /** Larger values are drawn on top. */
  order: number;
}

// OpenFreeMap: free vector tiles, no key, built for this kind of use.
const STYLES = {
  light: "https://tiles.openfreemap.org/styles/positron",
  dark: "https://tiles.openfreemap.org/styles/dark",
};

const SOURCE = "points";

function toGeoJSON(points: MapPoint[]): FeatureCollection<Point> {
  return {
    type: "FeatureCollection",
    features: points.map((p) => ({
      type: "Feature",
      id: p.id,
      geometry: { type: "Point", coordinates: [p.longitude, p.latitude] },
      properties: { id: p.id, color: p.color, radius: p.radius, order: p.order },
    })),
  };
}

/** Show place names in the interface language where OpenStreetMap has them. */
function localiseLabels(map: maplibregl.Map, lang: string) {
  for (const layer of map.getStyle().layers) {
    if (layer.type !== "symbol" || !map.getLayoutProperty(layer.id, "text-field")) continue;
    map.setLayoutProperty(layer.id, "text-field", [
      "coalesce",
      ["get", `name:${lang}`],
      ["get", "name:latin"],
      ["get", "name"],
    ]);
  }
}

function addLayers(map: maplibregl.Map, data: FeatureCollection, outline: string) {
  if (map.getSource(SOURCE)) return;
  map.addSource(SOURCE, { type: "geojson", data });
  map.addLayer({
    id: "points",
    type: "circle",
    source: SOURCE,
    layout: { "circle-sort-key": ["get", "order"] },
    paint: {
      "circle-color": ["get", "color"],
      "circle-radius": ["get", "radius"],
      "circle-opacity": 0.78,
      "circle-stroke-color": outline,
      "circle-stroke-width": 1,
    },
  });
  map.addLayer({
    id: "selected",
    type: "circle",
    source: SOURCE,
    filter: ["==", ["get", "id"], -1],
    paint: {
      "circle-color": "rgba(0,0,0,0)",
      "circle-radius": ["+", ["get", "radius"], 4],
      "circle-stroke-color": outline,
      "circle-stroke-width": 2.5,
    },
  });
}

export function MapView({
  points,
  bounds,
  selectedId,
  onSelect,
  label,
  height = 420,
}: {
  points: MapPoint[];
  bounds: LngLatBoundsLike;
  selectedId: number | null;
  onSelect: (id: number) => void;
  label: string;
  height?: number;
}) {
  const { resolvedTheme, lang } = usePreferences();
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const data = useRef(toGeoJSON(points));
  const selected = useRef(selectedId);
  const select = useRef(onSelect);
  const outline = useRef("");
  const styleUrl = useRef(STYLES[resolvedTheme]);
  const language = useRef(lang);
  language.current = lang;

  data.current = toGeoJSON(points);
  selected.current = selectedId;
  select.current = onSelect;
  outline.current = resolvedTheme === "dark" ? "#ecebe6" : "#1c1b19";

  // Create the map once.
  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: styleUrl.current,
      bounds,
      fitBoundsOptions: { padding: 24 },
      attributionControl: { compact: true },
      cooperativeGestures: true,
      dragRotate: false,
      pitchWithRotate: false,
    });
    map.touchZoomRotate.disableRotation();
    // Fires for the first style and again after every setStyle, which drops our layers.
    map.on("style.load", () => {
      localiseLabels(map, language.current);
      addLayers(map, data.current, outline.current);
      map.setFilter("selected", ["==", ["get", "id"], selected.current ?? -1]);
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.getCanvas().setAttribute("aria-label", label);

    map.on("click", "points", (event) => {
      const id = event.features?.[0]?.properties?.id;
      if (typeof id === "number") select.current(id);
    });
    map.on("mouseenter", "points", () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", "points", () => (map.getCanvas().style.cursor = ""));

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
    // The map is created once; later prop changes are applied by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Theme: swap the base style only when it actually changes; "style.load" above then
  // puts our layers back on top.
  useEffect(() => {
    const next = STYLES[resolvedTheme];
    if (!mapRef.current || styleUrl.current === next) return;
    styleUrl.current = next;
    mapRef.current.setStyle(next);
  }, [resolvedTheme]);

  // Language.
  useEffect(() => {
    const map = mapRef.current;
    if (map?.isStyleLoaded()) localiseLabels(map, lang);
  }, [lang]);

  // Data.
  useEffect(() => {
    const source = mapRef.current?.getSource(SOURCE) as GeoJSONSource | undefined;
    source?.setData(toGeoJSON(points));
  }, [points]);

  // Selection.
  useEffect(() => {
    const map = mapRef.current;
    if (map?.getLayer("selected")) {
      map.setFilter("selected", ["==", ["get", "id"], selectedId ?? -1]);
    }
  }, [selectedId]);

  return (
    <div ref={container} className="map" style={{ ["--map-height" as string]: `${height}px` }} />
  );
}
