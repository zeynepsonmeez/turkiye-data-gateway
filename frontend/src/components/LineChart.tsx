import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";

import { linearScale, nearestIndex, niceTicks } from "../lib/scale";

export interface ChartPoint {
  t: number;
  v: number;
}

const MARGIN = { top: 12, right: 12, bottom: 28, left: 56 };

/**
 * A single-series line chart drawn in SVG.
 *
 * Hover or use the arrow keys to read values. The accessible name summarises the series,
 * and the values are also available as a visually hidden table.
 */
export function LineChart({
  points,
  height = 240,
  formatValue,
  formatAxis,
  formatTime,
  summary,
  color = "var(--accent)",
  yMin,
  yMax,
}: {
  points: ChartPoint[];
  height?: number;
  formatValue: (value: number) => string;
  /** Tick labels; defaults to formatValue. */
  formatAxis?: (value: number) => string;
  formatTime: (t: number) => string;
  summary: string;
  color?: string;
  yMin?: number;
  yMax?: number;
}) {
  const wrapper = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const element = wrapper.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.max(240, Math.floor(entry.contentRect.width)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const geometry = useMemo(() => {
    const values = points.map((p) => p.v);
    const lo = yMin ?? Math.min(...values);
    const hi = yMax ?? Math.max(...values);
    const ticks = niceTicks(lo, hi, 4);
    const domain: [number, number] = [ticks[0] ?? lo, ticks[ticks.length - 1] ?? hi];
    const x = linearScale(
      [points[0]?.t ?? 0, points[points.length - 1]?.t ?? 1],
      [MARGIN.left, width - MARGIN.right],
    );
    const y = linearScale(domain, [height - MARGIN.bottom, MARGIN.top]);
    const path = points
      .map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`)
      .join("");
    const area = points.length
      ? `${path}L${x(points[points.length - 1]!.t).toFixed(1)},${height - MARGIN.bottom}` +
        `L${x(points[0]!.t).toFixed(1)},${height - MARGIN.bottom}Z`
      : "";
    const xTickCount = Math.max(2, Math.min(6, Math.floor(width / 120)));
    const xTicks =
      points.length > 1
        ? Array.from({ length: xTickCount }, (_, i) => {
            const index = Math.round((i / (xTickCount - 1)) * (points.length - 1));
            return points[index]!.t;
          })
        : [];
    return { x, y, ticks, path, area, xTicks, xs: points.map((p) => p.t) };
  }, [points, width, height, yMin, yMax]);

  const onPointer = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const t =
      (points[0]?.t ?? 0) +
      ((event.clientX - box.left - MARGIN.left) / (width - MARGIN.left - MARGIN.right)) *
        ((points[points.length - 1]?.t ?? 0) - (points[0]?.t ?? 0));
    setActive(nearestIndex(geometry.xs, t));
  };

  const onKey = (event: KeyboardEvent<SVGSVGElement>) => {
    if (!points.length) return;
    const last = points.length - 1;
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: -last, End: last }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    setActive((current) => Math.max(0, Math.min(last, (current ?? last) + step)));
  };

  const point = active !== null ? points[active] : undefined;

  return (
    <div className="chart" ref={wrapper}>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={summary}
        tabIndex={0}
        onPointerMove={onPointer}
        onPointerLeave={() => setActive(null)}
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
      >
        {geometry.ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={MARGIN.left}
              x2={width - MARGIN.right}
              y1={geometry.y(tick)}
              y2={geometry.y(tick)}
              className="chart__grid"
            />
            <text x={MARGIN.left - 8} y={geometry.y(tick)} className="chart__label" textAnchor="end" dy="0.32em">
              {(formatAxis ?? formatValue)(tick)}
            </text>
          </g>
        ))}
        {geometry.xTicks.map((t, i) => (
          <text
            key={`${t}-${i}`}
            x={geometry.x(t)}
            y={height - 8}
            className="chart__label"
            textAnchor={i === 0 ? "start" : i === geometry.xTicks.length - 1 ? "end" : "middle"}
          >
            {formatTime(t)}
          </text>
        ))}
        <path d={geometry.area} fill={color} opacity={0.08} />
        <path d={geometry.path} fill="none" stroke={color} strokeWidth={1.75} strokeLinejoin="round" />
        {point && (
          <g>
            <line
              x1={geometry.x(point.t)}
              x2={geometry.x(point.t)}
              y1={MARGIN.top}
              y2={height - MARGIN.bottom}
              className="chart__cursor"
            />
            <circle cx={geometry.x(point.t)} cy={geometry.y(point.v)} r={3.5} fill={color} />
          </g>
        )}
      </svg>
      {point && (
        <div
          className="chart__tooltip"
          style={{
            left: Math.min(width - 150, Math.max(0, geometry.x(point.t) - 70)),
          }}
          aria-live="polite"
        >
          <span className="faint">{formatTime(point.t)}</span>
          <strong className="num">{formatValue(point.v)}</strong>
        </div>
      )}
      <table className="visually-hidden">
        <tbody>
          {points.map((p) => (
            <tr key={p.t}>
              <td>{formatTime(p.t)}</td>
              <td>{formatValue(p.v)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
