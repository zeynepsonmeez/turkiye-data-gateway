/** Formatting. Times are shown in Türkiye time (Europe/Istanbul) because the data is. */

export type Lang = "tr" | "en";

const TZ = "Europe/Istanbul";
const locale = (lang: Lang) => (lang === "tr" ? "tr-TR" : "en-GB");

export function formatDateTime(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale(lang), {
    timeZone: TZ,
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

export function formatTime(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(locale(lang), {
    timeZone: TZ,
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

/** A calendar date such as a bulletin date ("2026-12-31"), not shifted by time zone. */
export function formatDay(day: string, lang: Lang, withYear = true): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Intl.DateTimeFormat(locale(lang), {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    ...(withYear ? { year: "numeric" } : {}),
  }).format(new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1)));
}

export function formatNumber(value: number, lang: Lang, digits = 2): string {
  return new Intl.NumberFormat(locale(lang), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** TCMB rates arrive as "51.599300"; show four decimals, as TCMB publishes them. */
export function formatRate(value: string | null, lang: Lang): string {
  if (value === null) return "—";
  return formatNumber(Number(value), lang, 4);
}

export function percentChange(current: number, previous: number): number {
  return ((current - previous) / previous) * 100;
}

export function formatSignedPercent(value: number, lang: Lang): string {
  // Decide the sign on the rounded value, so -0.004 % reads ±0.00 %, not −0.00 %.
  const rounded = Math.round(value * 100) / 100;
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "±";
  return `${sign}${formatNumber(Math.abs(rounded), lang, 2)}%`;
}

/** Direction of a change as shown (after rounding), for colouring. */
export function changeDirection(value: number): "up" | "down" | "flat" {
  const rounded = Math.round(value * 100) / 100;
  return rounded > 0 ? "up" : rounded < 0 ? "down" : "flat";
}

const RELATIVE_STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["second", 60],
  ["minute", 60],
  ["hour", 24],
  ["day", 30],
  ["month", 12],
  ["year", Infinity],
];

export function formatRelative(iso: string, lang: Lang, now: number = Date.now()): string {
  let value = (new Date(iso).getTime() - now) / 1000;
  const format = new Intl.RelativeTimeFormat(locale(lang), { numeric: "auto" });
  for (const [unit, size] of RELATIVE_STEPS) {
    if (Math.abs(value) < size) return format.format(Math.round(value), unit);
    value /= size;
  }
  return format.format(Math.round(value), "year");
}

export function isoDaysAgo(days: number, from: Date = new Date()): string {
  return new Date(from.getTime() - days * 86_400_000).toISOString();
}

export function dayString(date: Date): string {
  return date.toISOString().slice(0, 10);
}
