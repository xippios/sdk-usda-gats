# Partner codes per flow and the Census Bureau's figures, 2026-12-04

- `Y1` (Leeward-Windward Islands), a parent, answers the imports, the re-exports and the
  customs-district imports of August 2026 under its own code: 27, 92 and 31 records. Its
  district imports add up to its Census imports by HS10 code, as Iceland's do.
- `CK` (Cocos (Keeling) Islands) and `KT` (Christmas Island), children of `AS`
  (Australia), answer the exports of August 2026 with an empty list, as `NF` (Norfolk
  Island) did. So `AS`'s 669 records are `A2`'s alone and the sum of the children recorded
  alike, `HM` (Heard Island and McDonald Islands) not recorded, and whether a parent answers
  the sum of its children stays open.
- The region codes `05`, `13` and `16` answer the exports of August 2026 with an empty
  list, as `01` and `18` did.
- The Census Bureau's international trade API answers its variable lists without a key and
  redirects a data request without one to its page of a missing key. No Census figure was
  set beside a GATS record, so the unit of each quantity and the currency of each value
  stay unknown (https://github.com/xippios/sdk-usda-gats/issues/26).

## Basis

- `uv run python scripts/record_partner_codes.py` with the key, once, on 2026-12-04 at
  21:32 UTC: 8 requests to `https://api.fas.usda.gov`, each recorded once by core's
  `record` through the package's client, all answered HTTP 200
  (https://github.com/xippios/sdk-usda-gats/issues/25).
- `uv run python scripts/probe_census_figures.py --keep <folder>` without a key, twice, at
  21:27 and 21:34 UTC: 3 requests each to `https://api.census.gov`, none recorded. Each run
  stopped at its first data request, before the other two.
- The datasets' examples pages,
  https://api.census.gov/data/timeseries/intltrade/exports/hs/examples.html and
  https://api.census.gov/data/timeseries/intltrade/imports/hs/examples.html, read on
  2026-12-04.

## A parent per flow

| Request | Answer | Fixture |
| --- | --- | --- |
| `/api/gats/censusImports/partnerCode/Y1/year/2026/month/8` | 27 records | `tests/fixtures/get_census_import/Y1_2026_8.json` |
| `/api/gats/censusReExports/partnerCode/Y1/year/2026/month/8` | 92 records | `tests/fixtures/get_census_re_exports/Y1_2026_8.json` |
| `/api/gats/customsDistrictImports/partnerCode/Y1/year/2026/month/8` | 31 records | `tests/fixtures/get_customs_districts_imports/Y1_2026_8.json` |

Every record carries `countryCode` `Y1`. For each HS10 code, the district records' `value`,
`quantity1`, `quantity2` and five import fields add up to the Census import record of the
same code, and both answers name the same codes. The exports of `Y1`, recorded on
2026-10-28, hold every HS10 code of `AC` (Antigua and Barbuda) at no lower a value. No
child of `Y1` was recorded in the other flows, so no answer shows whether `Y1`'s records
are the sum of its children's.

## A child of Australia

| Request | Answer | Fixture |
| --- | --- | --- |
| `/api/gats/censusExports/partnerCode/CK/year/2026/month/8` | `[]` | `tests/fixtures/get_census_exports/CK_2026_8.json` |
| `/api/gats/censusExports/partnerCode/KT/year/2026/month/8` | `[]` | `tests/fixtures/get_census_exports/KT_2026_8.json` |

`AS` answered the 669 records of `A2` apart from the code on 2026-10-28, and `NF` answered
none. With `CK` and `KT` empty too, `A2` alone and the sum of the children recorded answer
alike, so the month cannot tell the two readings apart. `HM` (Heard Island and McDonald
Islands), the one child of `AS` left, was not recorded.

## The region codes

| Request | Answer | Fixture |
| --- | --- | --- |
| `/api/gats/censusExports/partnerCode/05/year/2026/month/8` | `[]` | `tests/fixtures/get_census_exports/05_2026_8.json` |
| `/api/gats/censusExports/partnerCode/13/year/2026/month/8` | `[]` | `tests/fixtures/get_census_exports/13_2026_8.json` |
| `/api/gats/censusExports/partnerCode/16/year/2026/month/8` | `[]` | `tests/fixtures/get_census_exports/16_2026_8.json` |

`05` (Latin American Integration Association), `13` (US Miscellaneous Pacific Islands) and
`16` (Southern African Customs Union) answered as `01` and `18` did on 2026-10-28. An empty
answer is no refusal, and the package refuses none of the five.

## The Census Bureau's figures

Each run of the probe sent these requests, without a key:

| Request | Answer |
| --- | --- |
| https://api.census.gov/data/timeseries/intltrade/exports/hs/variables.json | HTTP 200, 7,890 bytes |
| https://api.census.gov/data/timeseries/intltrade/imports/hs/variables.json | HTTP 200, 13,710 bytes |
| `https://api.census.gov/data/timeseries/intltrade/exports/hs?get=E_COMMODITY,CTY_NAME,DF,ALL_VAL_MO,QTY_1_MO,QTY_2_MO,UNIT_QY1,UNIT_QY2&CTY_CODE=5700&COMM_LVL=HS10&time=2026-08` | HTTP 302 Found to `https://api.census.gov/data/missing_key.html` |

The lists hold every variable the probe asks for, 41 for the exports and 70 for the
imports, and their labels name no currency: `ALL_VAL_MO` "15-digit Total Value", `QTY_1_MO`
"15-digit Quantity 1", `UNIT_QY1` "3-character Export Unit of Quantity 1", `GEN_CIF_MO`
"15-digit General Imports, CIF Value", `GEN_CHA_MO` "15-digit General Imports, Charges".
`time` is the one variable marked as a predicate alone, a year and a month. The examples
pages build a data request as the probe does, `get` with the fields, `time=2013-01` and
`CTY_CODE`, and say that every data query takes a key. The probe sends none, so the
comparison with `tests/fixtures/get_census_exports/CH_2026_8.json`,
`tests/fixtures/get_census_import/CH_2026_8.json` and
`tests/fixtures/get_census_re_exports/IC_2026_8.json` was not made, and the HS10 exports to
Iceland and the imports from China were not asked for.
