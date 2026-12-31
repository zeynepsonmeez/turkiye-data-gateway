import type { AqiCategory, SourceHealth } from "../lib/api";
import { AQI_TOKEN, magnitudeBand } from "../lib/bands";
import type { MessageKey } from "../lib/messages";
import { usePreferences } from "../lib/preferences";

const HEALTH_TONE: Record<SourceHealth, "ok" | "warn" | "bad" | "neutral"> = {
  ok: "ok",
  degraded: "warn",
  stale: "warn",
  circuit_open: "bad",
  never_run: "neutral",
};

export function HealthBadge({ health }: { health: SourceHealth }) {
  const { t } = usePreferences();
  return (
    <span className={`badge badge--${HEALTH_TONE[health]}`}>
      <span className="badge__dot" aria-hidden="true" />
      {t(`health.${health}` as MessageKey)}
    </span>
  );
}

export function AqiValue({ aqi, category }: { aqi: number | null; category: AqiCategory | null }) {
  const { t } = usePreferences();
  if (aqi === null || category === null) return <span className="faint">—</span>;
  return (
    <span className="aqi">
      <span className="aqi__swatch" style={{ background: `var(${AQI_TOKEN[category]})` }} aria-hidden="true" />
      <span className="num aqi__value">{Math.round(aqi)}</span>
      <span className="aqi__label">{t(`aqi.${category}` as MessageKey)}</span>
    </span>
  );
}

export function Magnitude({ value }: { value: number }) {
  const band = magnitudeBand(value);
  return (
    <span className="magnitude num" style={{ ["--band" as string]: `var(${band.token})` }}>
      {value.toFixed(1)}
    </span>
  );
}
