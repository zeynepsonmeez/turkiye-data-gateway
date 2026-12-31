/**
 * Turkish currency names in sentence case. TCMB publishes them in capitals ("ABD DOLARI"),
 * and lower-casing them automatically would break acronyms (ABD) and dotted/dotless i.
 */
const TR_NAMES: Record<string, string> = {
  USD: "ABD doları",
  EUR: "Euro",
  GBP: "İngiliz sterlini",
  CHF: "İsviçre frangı",
  JPY: "Japon yeni",
  AUD: "Avustralya doları",
  CAD: "Kanada doları",
  DKK: "Danimarka kronu",
  SEK: "İsveç kronu",
  NOK: "Norveç kronu",
  KWD: "Kuveyt dinarı",
  SAR: "Suudi Arabistan riyali",
  RON: "Rumen leyi",
  RUB: "Rus rublesi",
  CNY: "Çin yuanı",
  PKR: "Pakistan rupisi",
  QAR: "Katar riyali",
  KRW: "Güney Kore wonu",
  AZN: "Azerbaycan manatı",
  AED: "BAE dirhemi",
  KZT: "Kazakistan tengesi",
  XDR: "Özel çekme hakkı (SDR)",
};

function titleCase(name: string): string {
  return name.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
}

export function currencyName(
  code: string,
  nameTr: string,
  nameEn: string,
  lang: "tr" | "en",
): string {
  if (lang === "tr") return TR_NAMES[code] ?? nameTr;
  // English names from TCMB are capitals too ("US DOLLAR"); keep SDR-style acronyms.
  return titleCase(nameEn).replace(/\(Sdr\)/, "(SDR)").replace(/^Us /, "US ");
}
