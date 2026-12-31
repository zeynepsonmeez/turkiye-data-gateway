import type { AqiCategory } from "./api";

/** Magnitude bands used for colour and size on the map and in lists. */
export const MAGNITUDE_BANDS = [
  { min: -Infinity, token: "--mag-1", label: "< 3" },
  { min: 3, token: "--mag-2", label: "3–4" },
  { min: 4, token: "--mag-3", label: "4–5" },
  { min: 5, token: "--mag-4", label: "5–6" },
  { min: 6, token: "--mag-5", label: "≥ 6" },
] as const;

export function magnitudeBand(magnitude: number): (typeof MAGNITUDE_BANDS)[number] {
  let band: (typeof MAGNITUDE_BANDS)[number] = MAGNITUDE_BANDS[0];
  for (const candidate of MAGNITUDE_BANDS) {
    if (magnitude >= candidate.min) band = candidate;
  }
  return band;
}

/** Circle radius in px: area grows with energy, but stays readable at both ends. */
export function magnitudeRadius(magnitude: number): number {
  return Math.round(Math.min(22, Math.max(3, 2.2 * 1.45 ** magnitude)));
}

export const AQI_CATEGORIES: AqiCategory[] = [
  "good",
  "moderate",
  "unhealthy_for_sensitive",
  "unhealthy",
  "very_unhealthy",
  "hazardous",
];

export const AQI_TOKEN: Record<AqiCategory, string> = {
  good: "--aqi-good",
  moderate: "--aqi-moderate",
  unhealthy_for_sensitive: "--aqi-sensitive",
  unhealthy: "--aqi-unhealthy",
  very_unhealthy: "--aqi-very",
  hazardous: "--aqi-hazardous",
};

/** Upper bound of each band, matching the API (national index = US EPA breakpoints). */
export const AQI_UPPER: Record<AqiCategory, number> = {
  good: 50,
  moderate: 100,
  unhealthy_for_sensitive: 150,
  unhealthy: 200,
  very_unhealthy: 300,
  hazardous: 500,
};

export function cssVar(token: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}
