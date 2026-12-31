/**
 * Data hooks. Refetch intervals follow how often each source changes; the API's own cache
 * makes repeated requests cheap, and refetching pauses while the tab is hidden.
 */

import { useQuery } from "@tanstack/react-query";

import {
  query,
  request,
  type AirReadings,
  type AirStation,
  type FxBulletin,
  type FxHistory,
  type Page,
  type Quake,
  type Source,
} from "./api";
import { dayString, isoDaysAgo } from "./format";

const MINUTE = 60_000;

export function useQuakes(days: number, minMag: number | null) {
  return useQuery({
    queryKey: ["quakes", days, minMag],
    queryFn: ({ signal }) =>
      request<Page<Quake>>(
        `/v1/quakes${query({ since: isoDaysAgo(days), min_mag: minMag, limit: 500 })}`,
        { signal },
      ),
    refetchInterval: MINUTE,
  });
}

export function useFxBulletin(date?: string) {
  return useQuery({
    queryKey: ["fx", "rates", date ?? "latest"],
    queryFn: ({ signal }) => request<FxBulletin>(`/v1/fx/rates${query({ date })}`, { signal }),
    refetchInterval: 30 * MINUTE,
  });
}

/** The bulletin before `bulletinDate`, for day-on-day change. */
export function usePreviousFxBulletin(bulletinDate: string | undefined) {
  const previousDay = bulletinDate
    ? dayString(new Date(Date.parse(`${bulletinDate}T00:00:00Z`) - 86_400_000))
    : undefined;
  return useQuery({
    queryKey: ["fx", "rates", previousDay],
    queryFn: ({ signal }) =>
      request<FxBulletin>(`/v1/fx/rates${query({ date: previousDay })}`, { signal }),
    enabled: Boolean(previousDay),
    staleTime: 60 * MINUTE,
  });
}

export function useFxHistory(code: string, days: number) {
  return useQuery({
    queryKey: ["fx", "history", code, days],
    queryFn: ({ signal }) =>
      request<FxHistory>(
        `/v1/fx/${code.toLowerCase()}/history${query({ since: dayString(new Date(isoDaysAgo(days))) })}`,
        { signal },
      ),
    staleTime: 30 * MINUTE,
  });
}

export function useAirStations() {
  return useQuery({
    queryKey: ["air", "stations"],
    queryFn: ({ signal }) => request<AirStation[]>("/v1/air/stations", { signal }),
    refetchInterval: 10 * MINUTE,
  });
}

export function useAirReadings(stationId: number | null) {
  return useQuery({
    queryKey: ["air", "readings", stationId],
    queryFn: ({ signal }) =>
      request<AirReadings>(`/v1/air/stations/${stationId}/readings`, { signal }),
    enabled: stationId !== null,
    refetchInterval: 10 * MINUTE,
  });
}

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => request<Source[]>("/v1/meta/sources", { signal }),
    refetchInterval: MINUTE,
  });
}
