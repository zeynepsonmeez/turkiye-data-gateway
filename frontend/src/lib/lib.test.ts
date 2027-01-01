import { describe, expect, it } from "vitest";

import { detailOf } from "./api";
import { isChunkLoadError } from "./errors";
import { magnitudeBand, magnitudeRadius } from "./bands";
import { formatDay, formatRate, formatRelative, formatSignedPercent, percentChange } from "./format";
import { en, tr } from "./messages";
import { interpolate } from "./preferences";
import { linearScale, nearestIndex, niceTicks } from "./scale";

describe("messages", () => {
  it("has the same keys in Turkish and English", () => {
    expect(Object.keys(tr).sort()).toEqual(Object.keys(en).sort());
  });

  it("uses the same placeholders in both languages", () => {
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const key of Object.keys(en) as (keyof typeof en)[]) {
      expect(placeholders(tr[key]), key).toEqual(placeholders(en[key]));
    }
  });

  it("interpolates and leaves unknown placeholders visible", () => {
    expect(interpolate("{count} of {total}", { count: 3, total: 5 })).toBe("3 of 5");
    expect(interpolate("{missing}", {})).toBe("{missing}");
  });
});

describe("format", () => {
  it("shows TCMB rates with four decimals in the reader's locale", () => {
    expect(formatRate("51.599300", "en")).toBe("51.5993");
    expect(formatRate("51.599300", "tr")).toBe("51,5993");
    expect(formatRate(null, "en")).toBe("—");
  });

  it("formats a bulletin date without shifting it across time zones", () => {
    expect(formatDay("2026-12-31", "en")).toBe("31 Dec 2026");
  });

  it("signs percentage changes with a true minus sign", () => {
    expect(formatSignedPercent(percentChange(102, 100), "en")).toBe("+2.00%");
    expect(formatSignedPercent(-0.5, "en")).toBe("−0.50%");
    expect(formatSignedPercent(0, "en")).toBe("±0.00%");
    expect(formatSignedPercent(-0.004, "en")).toBe("±0.00%");
  });

  it("formats relative times", () => {
    const now = Date.parse("2026-12-31T12:00:00Z");
    expect(formatRelative("2026-12-31T11:58:00Z", "en", now)).toBe("2 minutes ago");
    expect(formatRelative("2026-12-31T09:00:00Z", "en", now)).toBe("3 hours ago");
  });
});

describe("bands", () => {
  it("assigns magnitude bands at their lower bounds", () => {
    expect(magnitudeBand(2.9).token).toBe("--mag-1");
    expect(magnitudeBand(3).token).toBe("--mag-2");
    expect(magnitudeBand(6.4).token).toBe("--mag-5");
  });

  it("keeps circle sizes readable at both ends", () => {
    expect(magnitudeRadius(0.5)).toBeGreaterThanOrEqual(3);
    expect(magnitudeRadius(7.8)).toBeLessThanOrEqual(22);
    expect(magnitudeRadius(5)).toBeGreaterThan(magnitudeRadius(3));
  });
});

describe("scale", () => {
  it("maps a domain onto a range", () => {
    const y = linearScale([0, 100], [200, 0]);
    expect(y(0)).toBe(200);
    expect(y(50)).toBe(100);
  });

  it("chooses round tick values that cover the data", () => {
    expect(niceTicks(51.2, 54.7, 4)).toEqual([51, 52, 53, 54, 55]);
    const ticks = niceTicks(0, 138, 4);
    expect(ticks[0]).toBe(0);
    expect(ticks[ticks.length - 1]).toBeGreaterThanOrEqual(138);
  });

  it("finds the nearest point", () => {
    expect(nearestIndex([0, 10, 20, 30], 14)).toBe(1);
    expect(nearestIndex([0, 10, 20, 30], 16)).toBe(2);
    expect(nearestIndex([], 5)).toBe(-1);
  });
});

/** Keys shown as headings: menu, page, panel and chart titles. */
const HEADING_KEYS = [
  "nav.overview",
  "nav.quakes",
  "nav.fx",
  "nav.air",
  "nav.status",
  "nav.developers",
  "overview.quakes",
  "overview.fx",
  "overview.air",
  "overview.sources",
  "quakes.title",
  "fx.title",
  "fx.chart.title",
  "air.title",
  "air.chart.title",
  "air.pollutants",
  "status.title",
  "dev.title",
  "dev.quickstart",
  "dev.endpoints",
  "dev.limits",
  "dev.account",
  "keys.title",
  "keys.new.title",
] as const;

// Short function words stay lower-case in title case.
const MINOR_WORDS = new Set(["at", "in", "of", "and", "the", "ve", "ile"]);

describe("headings", () => {
  it.each(HEADING_KEYS)("%s is in title case in both languages", (key) => {
    for (const text of [en[key], tr[key]]) {
      const words = text.replace(/\{\w+\}/g, "X").split(/[\s,]+/).filter(Boolean);
      for (const [i, word] of words.entries()) {
        if (i > 0 && MINOR_WORDS.has(word)) continue;
        const first = word.replace(/^[("']/, "").charAt(0);
        // Letters only; units and symbols such as "(µg/m³)" are left alone.
        if (/\p{L}/u.test(first) && first !== "µ") {
          expect(first, `${key}: "${text}"`).toBe(first.toLocaleUpperCase("tr"));
        }
      }
    }
  });
});


describe("detailOf", () => {
  it("reads RFC 9457 problems, preferring the first field error", () => {
    expect(detailOf({ detail: "not signed in" }, "x")).toBe("not signed in");
    expect(
      detailOf({ detail: "the request is not valid", errors: [{ msg: "bad e-mail" }] }, "x"),
    ).toBe("bad e-mail");
    expect(detailOf(null, "fallback")).toBe("fallback");
  });
});

describe("isChunkLoadError", () => {
  it.each([
    "Failed to fetch dynamically imported module: https://x/assets/Quakes-abc.js", // Chrome
    "Importing a module script failed.", // Safari
    "error loading dynamically imported module: https://x/assets/Air-def.js", // Firefox
  ])("recognises %s", (message) => {
    expect(isChunkLoadError(new TypeError(message))).toBe(true);
  });

  it("leaves other errors alone", () => {
    expect(isChunkLoadError(new TypeError("Cannot read properties of undefined"))).toBe(false);
    expect(isChunkLoadError("not an error")).toBe(false);
  });
});
