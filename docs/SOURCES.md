# Data source survey

Checked on 2026-12-31 by calling each endpoint directly. Response times are single requests from Türkiye and only indicate order of magnitude.

## Phase 1 sources

| Source | Endpoint | Format | Key needed | Response | Terms and notes |
|---|---|---|---|---|---|
| AFAD earthquakes | `https://servisnet.afad.gov.tr/apigateway/deprem/apiv2/event/filter?start=&end=&minmag=&format=json` (the old `deprem.afad.gov.tr/apiv2` URL redirects here) | JSON | No | ~0.5–1 s, 15 KB for two days at M≥2 | No published terms found; cite AFAD. Data quirk: offshore events carry the nearest province, e.g. a Mediterranean event labelled "İzmir / Çeşme". |
| Kandilli Observatory earthquakes | `http://www.koeri.boun.edu.tr/scripts/lst0.asp` | HTML page with a fixed-width text list, windows-1254 | No | ~0.9 s, 72 KB | Copyright Boğaziçi University. Use with attribution; no commercial use without written permission. Plain HTTP only. Needs a text parser. |
| TCMB exchange rates | `https://www.tcmb.gov.tr/kurlar/today.xml`, history: `https://www.tcmb.gov.tr/kurlar/YYYYMM/DDMMYYYY.xml` | XML | No | ~0.4–0.8 s, 9 KB | Daily bulletin on business days; no file on weekends and holidays. EVDS (needs a key) is not required for these rates. robots.txt allows the paths. |
| İBB Open Data Portal | `https://data.ibb.gov.tr/api/3/action/...` (CKAN API) | JSON | No | ~1.1 s for `package_list` | Licence is set per dataset (check `license_id`). robots.txt disallows `/api/` for crawlers and sets `Crawl-Delay: 10`; keep scheduled calls rare and identify the client with a User-Agent. |

## Phase 2 sources

| Source | Endpoint | Format | Key needed | Response | Terms and notes |
|---|---|---|---|---|---|
| İBB air quality | `https://api.ibb.gov.tr/havakalitesi/OpenDataPortalHandler/GetAQIStations`, measurements: `GetAQIByStationId?StationId=&StartDate=&EndDate=` | JSON | No | ~0.5–0.7 s | Istanbul only. Hourly concentrations (PM10, SO2, O3, NO2, CO) and AQI with a Turkish status text. Station locations as WKT points. Read times and the request window are Istanbul local time. **The window must start on the hour:** with minutes in `StartDate` the API returns one row per hour with every value null (checked 2027-01-01). |
| Open-Meteo air quality | `https://air-quality-api.open-meteo.com/v1/air-quality?latitude=&longitude=&current=` | JSON | No | ~1.5 s | Model data, not station measurements; covers all of Türkiye. Free for non-commercial use with attribution. |
| Fuel prices (Opet) | `https://api.opet.com.tr/api/fuelprices/prices?ProvinceCode=34` | JSON | No | **~5.1 s** | Undocumented endpoint used by the company website; no published terms. Can change or disappear without notice. Use rarely, cache aggressively, and treat as optional. |
| EPDK fuel prices | `https://www.epdk.gov.tr/...` | HTML | No | ~2.6 s | No machine-readable API found. Not usable without scraping. |
| Ministry air quality (SİM) | `https://sim.csb.gov.tr/` | HTML app | No | ~1 s | No public API found. Not usable. |

## Decisions and status

This survey was written before the implementation. Where each source stands now:

| Source | Status |
|---|---|
| AFAD earthquakes | **Implemented**, the primary earthquake source |
| TCMB exchange rates | **Implemented**, with the history backfilled from the dated archive |
| İBB air quality API | **Implemented**. It is a separate endpoint from the İBB CKAN portal, which was surveyed as the city's data catalogue and is not used. |
| Kandilli earthquakes | **Planned** as a second earthquake source. The same event reported by both sources will then have to be merged. |
| Open-Meteo air quality | **Planned**, for the rest of the country; labelled as model data, not measurements |
| Fuel prices | **Not planned** until an official, documented source exists: the only working one is undocumented |
