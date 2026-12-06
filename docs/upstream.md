# SSM upstream contract

Verified against the public services in December 2026. These endpoints are web application interfaces. SSM’s pages describe the measurements and forecasts. A published API stability commitment, rate limit, or general data redistribution license for these endpoints could not be verified. Use the bounded live validator for contract changes and contact SSM before republishing bulk data.

| Purpose | Contract | Source |
| --- | --- | --- |
| Gamma station catalog | `GET https://karttjanst.ssm.se/data/gammastations`. A list of maps with `location.locationId`, `location.name` and public station metadata. `latest.date` is offset-aware, usually UTC. `latest.value` can be null, even for an ID retained in the catalog. Used by the opt-in validator. | [SSM gamma map](https://karttjanst.ssm.se/gammastationer) |
| Gamma hourly history | `GET https://karttjanst.ssm.se/data/getHistoryForStation` with `locationId`, `start` and `end` in UTC epoch milliseconds. `resolution: "Hour"` has `values` as `[epoch_ms, µSv/h]` pairs. Longer ranges may be returned aggregated by the map. | [SSM gamma monitoring](https://www.stralsakerhetsmyndigheten.se/omraden/miljoovervakning/radioaktiva-amnen/gammastralning-vid-marknivan/) |
| Current UV forecast | `GET https://www.stralsakerhetsmyndigheten.se/api/uvindex/{name}` with an inverted offset, `-1` for standard Swedish time and `-2` for daylight time. The `response.location.date` array has local dates, hourly index values and daily peaks. `response.collectedAt` uses UTC in the website JavaScript. | [SSM UV forecast](https://www.stralsakerhetsmyndigheten.se/omraden/sol-och-solarier/uv-index/), [CAMS update cadence](https://www.stralsakerhetsmyndigheten.se/aktuellt/nyheter/2024/ny-tjanst-for-uv-index-hjalper-dig-att-skydda-dig-i-solen/) |
| Historical location estimate | `POST https://www.stralsakerhetsmyndigheten.se/api/v1/suntime/calculate` with `skintypeId`, public `latitude/longitude`, Swedish local `dateStr`, and integer `hour`. The time-varying input comes from historical UV data. | [Min soltid](https://www.stralsakerhetsmyndigheten.se/minsoltid) |
| Fixed-UV estimate | `POST https://www.stralsakerhetsmyndigheten.se/api/v1/suntime/calculatewithindex` with `skintypeId` and the nearest integer UV index. SSM’s UI offers 1–30. The endpoint also accepts 0 and was observed returning its 240-minute duration at that input. | [How Min soltid works](https://www.stralsakerhetsmyndigheten.se/omraden/sol-och-solarier/rad-och-rekommendationer/berakna-min-soltid/sa-fungerar-min-soltid/) |

Gamma samples use the observation timestamp to select the newest valid result. The API can return an empty array, and publication can lag the observation. The short UTC window avoids daylight-saving and unbounded historical queries. Data outside the four-hour window is discarded. The conversion is 1 µSv/h = 1,000 nSv/h. This is ambient gamma dose rate measured by monitoring instruments, as opposed to accumulated dose.

UV forecasts are for clear skies and based on CAMS model output. SSM updates the source daily. Days can arrive out of order or be incomplete. Both 24-value days and 25-value chart days were observed. The extra endpoint at hour 24 does not represent another civil hour in the requested date. Select the current date and hourly index using the sent offset. Refetch on offset changes. At the autumn transition the repeated local hour maps to distinct UTC hours, and future hours are expressed at the offset used in the response. A null, missing, stale, or invalid reading is unavailable.

Both sun calculators return `result.safeTimeResults`. The three Swedish descriptions identify direct sun, partial shade and full shade. When `restOfDay` is false, `safeTime` is total minutes and matches the displayed hour and minute fields. When true, SSM displays qualitative text and the raw numeric field is unsuitable for display as minutes. A seasonal calculation for direct sun returned `13740` with the flag set. The integration keeps `rest_of_day` and skips the numeric state in this case. SSM’s web interface also presents guidance by age group. The calculator calls used here send the legacy skin type plus the location/time or UV input, without age or other health information. No exposure estimate is computed locally.

## Coverage

The public map returned 30 station identifiers. Parentheses here indicate station IDs.

| Gamma stations | Gamma stations | Gamma stations |
| --- | --- | --- |
| Bjuruklubb (20), legacy | Brämön (5) | Bjuröklubb (1279) |
| Fårösund (7) | Gielas (18), legacy | Gielas (1280) |
| Gävle (8) | Göteborg (17) | Hallands Väderö (16) |
| Hällum (21) | Järnäsklubb (6) | Karesuando (11) |
| Kilsbergen (1278) | Krångede (4) | Malmö (22) |
| Malå (19) | Mora (2) | Norrköping (1276) |
| Pajala (12) | Ritsem (9) | Sala (1) |
| Skarpö (25) | Skillinge (14) | Storön (10) |
| Sunne (15) | Tännäs (3) | Visingsö (24) |
| Växjö (1277) | Ölands Norra Udde (23) | Ölands Södra Udde (13) |

The two older instruments are labeled in the selector. The integration keeps saved station selections and can show an outage while you choose another source. It never substitutes a station with a different measurement history.

The UV list includes Abisko, Gotland, Gävle, Göteborg, Halmstad, Idre Fjäll, Jönköping, Karlstad, Kebnekaise, Malmö, Mora, Polcirkeln, Riksgränsen, Stockholm, Sundsvall, Sälen, Tänndalen, Umeå, Vemdalen, Öland, Örebro and Östersund. Where SSM’s calculator lists matching public coordinates, SSM receives those coordinates for location estimates. Other locations use the fixed-index estimate.

## Design and load

One config-entry coordinator isolates the four source results, tracks edge-triggered failures/recoveries, and shares results across sensors. It sleeps when there are no enabled entities listening. The client uses static HTTPS endpoints and a HA-owned session, one sequential pass, bounded decompressed response size, no redirects and ten-second timeouts. HTTP retry intervals apply per origin in the entry. Rate limiting on the website host can affect both forecast and calculator calls while gamma continues separately.

For one continuously active, fully configured entry, the previous 30-minute cycle typically made four successful requests, or 192/day. Gamma fallback added up to 96 more requests/day during outages. The normal candidate makes 48 gamma requests/day, about 8 UV downloads, about 24 location calculations and 1–24 fixed-index calls, depending on UV changes. The test clock verifies the 30-minute and hourly transitions, forecast reuse and stable timestamps. Live samples were roughly 100 bytes for hourly history, 900 bytes for the four-day UV forecast and 800 bytes per calculator response before transfer compression. Invalid requests retry on their normal schedule. Entries with overlapping selections can still make separate upstream requests, and successful cache storage per entry is bounded to one forecast and one result per method.

The typed API client has no Home Assistant dependencies and lives beside the integration. A separate library would add another release and compatibility surface without a second consumer. Consider extracting it if the API stabilizes or another consumer needs it.
