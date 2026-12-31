import { describe, expect, it } from "vitest";

import { currencyName } from "./currencies";

describe("currencyName", () => {
  it("uses proper Turkish names instead of TCMB's capitals", () => {
    expect(currencyName("USD", "ABD DOLARI", "US DOLLAR", "tr")).toBe("ABD doları");
    expect(currencyName("XYZ", "YENİ PARA", "NEW MONEY", "tr")).toBe("YENİ PARA");
  });

  it("title-cases English names and keeps acronyms", () => {
    expect(currencyName("USD", "ABD DOLARI", "US DOLLAR", "en")).toBe("US Dollar");
    expect(currencyName("XDR", "", "SPECIAL DRAWING RIGHT (SDR)", "en")).toBe(
      "Special Drawing Right (SDR)",
    );
  });
});
