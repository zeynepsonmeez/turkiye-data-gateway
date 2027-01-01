"""Turns Locust's CSV output into docs/PERFORMANCE.md and an SVG chart.

Every number in the report is read from loadtest/results; nothing is typed in by hand.
"""

import csv
import json
import os
import platform
import re
import statistics
from datetime import UTC, datetime
from pathlib import Path

RESULTS = Path("/results")
DOCS = Path("/docs")

MODES = [
    ("no-cache", "No cache", "API directly, Redis response cache off"),
    ("redis", "Redis", "API directly, Redis response cache on"),
    ("redis-nginx", "Redis + nginx", "Through nginx, 2 s micro-cache in front"),
]


def rows_of(stem: str) -> dict[str, dict[str, str]]:
    with open(RESULTS / f"{stem}_stats.csv", newline="") as handle:
        return {row["Name"]: row for row in csv.DictReader(handle)}


def cache_of(mode: str) -> dict:
    cache_file = RESULTS / f"{mode}_cache.json"
    return json.loads(cache_file.read_text()) if cache_file.exists() else {}


def rounds_of(mode: str) -> list[dict[str, dict[str, str]]]:
    """Every round of a scenario, in order."""
    paths = RESULTS.glob(f"{mode}-r*_stats.csv")
    number_of = lambda p: int(re.search(r"-r(\d+)_stats", p.name).group(1))  # noqa: E731
    return [rows_of(p.name.removesuffix("_stats.csv")) for p in sorted(paths, key=number_of)]


def median_round(rounds: list[dict[str, dict[str, str]]]) -> dict[str, dict[str, str]]:
    """The round with the median throughput: its p50, p95 and p99 come from one run."""
    ranked = sorted(rounds, key=lambda rows: number(rows["Aggregated"], "Requests/s"))
    return ranked[len(ranked) // 2]


def number(row: dict[str, str], column: str) -> float:
    value = row.get(column, "") or "0"
    return float(value) if value != "N/A" else 0.0


def share(counts: dict[str, int], keys: tuple[str, ...]) -> str:
    total = sum(counts.values())
    return f"{100 * sum(counts.get(k, 0) for k in keys) / total:.1f} %" if total else "—"


def bar_chart(data: list[tuple[str, float, float, float]]) -> str:
    """Two panels: p50/p95 latency (ms) and throughput (requests/s), one row per mode."""
    width, row_h, left, top, panel_w, gap = 760, 34, 120, 48, 280, 40
    height = top + row_h * len(data) + 40
    max_ms = max(p95 for _, _, p95, _ in data) or 1
    max_rps = max(rps for *_, rps in data) or 1
    ink, quiet, grid = "#1c1b19", "#75716a", "#e3e0d8"
    p50_c, p95_c, rps_c = "#8c887f", "#1c1b19", "#1d4ed8"
    x2 = left + panel_w + gap

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif" font-size="12">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="22" fill="{ink}" font-weight="600">Latency (ms)</text>',
        f'<rect x="{left + 90}" y="13" width="10" height="10" fill="{p50_c}"/>'
        f'<text x="{left + 104}" y="22" fill="{quiet}">p50</text>',
        f'<rect x="{left + 136}" y="13" width="10" height="10" fill="{p95_c}"/>'
        f'<text x="{left + 150}" y="22" fill="{quiet}">p95</text>',
        f'<text x="{x2}" y="22" fill="{ink}" font-weight="600">Throughput (requests/s)</text>',
    ]
    for i, (label, p50, p95, rps) in enumerate(data):
        y = top + i * row_h
        parts.append(f'<text x="{left - 10}" y="{y + 15}" fill="{ink}" text-anchor="end">{label}</text>')
        parts.append(f'<line x1="{left}" x2="{left + panel_w}" y1="{y + 26}" y2="{y + 26}" stroke="{grid}"/>')
        w95 = panel_w * p95 / max_ms
        w50 = panel_w * p50 / max_ms
        parts.append(f'<rect x="{left}" y="{y + 2}" width="{w95:.1f}" height="9" fill="{p95_c}"/>')
        parts.append(f'<rect x="{left}" y="{y + 13}" width="{w50:.1f}" height="9" fill="{p50_c}"/>')
        parts.append(
            f'<text x="{left + w95 + 6:.1f}" y="{y + 10}" fill="{quiet}">{p95:.0f}</text>'
            f'<text x="{left + w50 + 6:.1f}" y="{y + 21}" fill="{quiet}">{p50:.0f}</text>'
        )
        wr = panel_w * rps / max_rps
        parts.append(f'<line x1="{x2}" x2="{x2 + panel_w}" y1="{y + 26}" y2="{y + 26}" stroke="{grid}"/>')
        parts.append(f'<rect x="{x2}" y="{y + 5}" width="{wr:.1f}" height="14" fill="{rps_c}"/>')
        parts.append(f'<text x="{x2 + wr + 6:.1f}" y="{y + 16}" fill="{quiet}">{rps:,.0f}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> None:
    rounds = {mode: rounds_of(mode) for mode, *_ in MODES}
    loaded = {mode: (median_round(rounds[mode]), cache_of(mode)) for mode, *_ in MODES}
    count = len(rounds["no-cache"])
    users, duration = os.environ.get("USERS", "?"), os.environ.get("DURATION", "?")
    workers = os.environ.get("API_WORKERS", "?")
    single = {
        mode: rows_of(f"{mode}-single").get("Aggregated", {})
        for mode, *_ in MODES
        if (RESULTS / f"{mode}-single_stats.csv").exists()
    }

    summary = []
    for mode, label, _ in MODES:
        row = loaded[mode][0]["Aggregated"]
        summary.append(
            (label, number(row, "50%"), number(row, "95%"), number(row, "Requests/s"))
        )

    base = loaded["no-cache"][0]["Aggregated"]
    best = loaded["redis-nginx"][0]["Aggregated"]
    speedup = number(best, "Requests/s") / max(number(base, "Requests/s"), 1e-9)
    p95_drop = number(base, "95%") / max(number(best, "95%"), 1e-9)

    lines = [
        "# Performance",
        "",
        f"Measured {datetime.now(UTC):%Y-%m-%d} with Locust against {workers} API processes: "
        f"{users} concurrent clients "
        f"sending requests back to back for {duration} per scenario, after a 15 s warm-up, "
        f"in {count} rounds. Each figure below is from the round with the median throughput; "
        "the spread between rounds is in the last table. "
        "The workload mixes the requests the web app makes (latest and filtered "
        "earthquakes, radius searches, exchange rates and history, air quality stations).",
        "",
        f"With both cache layers, the stack served **{speedup:.1f}×** the requests per second "
        f"of the uncached API, and its 95th-percentile latency was **{p95_drop:.1f}×** lower.",
        "",
        "![Latency and throughput per scenario](images/loadtest.svg)",
        "",
        "| Scenario | Path | Requests | Failures | p50 | p95 | p99 | Requests/s | Redis hits | nginx hits |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, label, path in MODES:
        rows, cache = loaded[mode]
        row = rows["Aggregated"]
        lines.append(
            f"| {label} | {path} | {number(row, 'Request Count'):,.0f} | "
            f"{number(row, 'Failure Count'):,.0f} | {number(row, '50%'):.0f} ms | "
            f"{number(row, '95%'):.0f} ms | {number(row, '99%'):.0f} ms | "
            f"{number(row, 'Requests/s'):,.0f} | "
            f"{share(cache.get('api', {}), ('HIT', 'STALE')) if mode != 'no-cache' else '—'} | "
            f"{share(cache.get('micro', {}), ('HIT', 'STALE', 'UPDATING')) if mode == 'redis-nginx' else '—'} |"
        )

    if single:
        lines += [
            "",
            "## Service time (one client)",
            "",
            "With a single client no request waits behind another, so this is the time the "
            "stack itself needs per request. Under load, the numbers above add the time spent "
            "queueing.",
            "",
            "| Scenario | p50 | p95 | p99 |",
            "|---|---:|---:|---:|",
        ]
        for mode, label, _ in MODES:
            row = single.get(mode)
            if row:
                lines.append(
                    f"| {label} | {number(row, '50%'):.0f} ms | {number(row, '95%'):.0f} ms | "
                    f"{number(row, '99%'):.0f} ms |"
                )

    lines += [
        "",
        "## Per endpoint (p95)",
        "",
        "| Endpoint | No cache | Redis | Redis + nginx |",
        "|---|---:|---:|---:|",
    ]
    endpoints = [n for n in loaded["no-cache"][0] if n != "Aggregated"]
    for name in sorted(endpoints):
        cells = [
            f"{number(loaded[mode][0].get(name, {}), '95%'):.0f} ms" for mode, *_ in MODES
        ]
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")

    lines += [
        "",
        "## Between rounds",
        "",
        "The scenarios took turns within each round, so a slow moment on the machine hit all "
        "three. Mean ± standard deviation over the rounds:",
        "",
        "| Scenario | Requests/s per round | Requests/s | p95 per round | p95 |",
        "|---|---|---:|---|---:|",
    ]
    for mode, label, _ in MODES:
        rps = [number(rows["Aggregated"], "Requests/s") for rows in rounds[mode]]
        p95 = [number(rows["Aggregated"], "95%") for rows in rounds[mode]]
        spread = lambda v: statistics.stdev(v) if len(v) > 1 else 0.0  # noqa: E731
        lines.append(
            f"| {label} | {', '.join(f'{v:,.0f}' for v in rps)} | "
            f"{statistics.mean(rps):,.0f} ± {spread(rps):,.0f} | "
            f"{', '.join(f'{v:.0f}' for v in p95)} ms | "
            f"{statistics.mean(p95):.0f} ± {spread(p95):.0f} ms |"
        )
    lines += [
        "",
        "## How to read this",
        "",
        "- *Redis hits* counts `X-Cache: HIT` and `STALE` responses; *nginx hits* counts "
        "`X-Micro-Cache: HIT`, `STALE` and `UPDATING`. A request answered by nginx never "
        "reaches the API, so its Redis status is the one nginx stored.",
        "- Ingestion kept running during the test, so caches were invalidated whenever new "
        "earthquakes or readings arrived, as in production.",
        "- Rate limits were lifted for the load generator; that is the only difference from "
        "the production configuration (see `docker-compose.loadtest.yml`).",
        f"- Machine: Docker on {platform.system()} {platform.release()}, "
        f"{os.cpu_count()} CPUs visible to the containers, {workers} API processes "
        "(`API_WORKERS`). Absolute "
        "numbers depend on the machine; the ratios between scenarios are the point.",
        "",
        "Reproduce with `loadtest/run.sh` (`USERS=100 DURATION=120s ROUNDS=5 loadtest/run.sh` "
        "for a longer run).",
        "",
    ]

    (DOCS / "images").mkdir(parents=True, exist_ok=True)
    (DOCS / "images" / "loadtest.svg").write_text(bar_chart(summary))
    (DOCS / "PERFORMANCE.md").write_text("\n".join(lines))
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
