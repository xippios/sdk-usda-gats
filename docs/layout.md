# Layout

The files that every source of the family holds are laid out once, in the tree of
sdk-template's README,
[What gets generated](https://github.com/xippios/sdk-template/blob/main/README.md#what-gets-generated).
This file holds what `xippios-usda-gats` adds to that tree, a module, a task file, a
script or a test of its own, each with what it holds, and the change that adds one updates it.

The import path is `xippios.usda.gats` (sdk-core ADR-0006); `src/xippios/` is a
namespace package, and so is `src/xippios/usda/`, the provider level.
Where the API's operation ids repeat across its services, `api/` keeps one module per service
instead, named after the service, and this file says so (conventions §2).

```
src/xippios/usda/gats/
  _client.py       also LIFETIMES, how long the cache keeps every answer, by path prefix,
                   and the gateway of xippios.usda.fas, with no data path, whose policy
                   keeps the key's quota
  errors.py        the reasons UnknownCode names for GATS's codes, true of the packaged list and
                   of GATS's own, and the way to a newer code (conventions §5)
  models.py        also ProductType, written by hand for the value set the two release lists
                   document; each code field declares the packaged list that names it
  api/             one module per upstream operation, named after it in snake case without
                   the GATSData_ prefix, e.g. get_census_exports, get_countries,
                   get_un_trade_export_data_release_info; each returns core's Answer, and
                   get_commodities keeps the parsed HS10 list for a day in COMMODITIES,
                   core's ParsedKeep
  tasks.py         also SERIES, the series' ceiling, core's Ceiling, and its two hooks, and the
                   look-ups of a country, a region, a district and an HS6 code that the packaged
                   lists lack, and Origin, the list that a list task answers from
  params.py        also COUNTRIES, REGIONS, HS6_CODES, UNITS and DISTRICTS, the packaged lists
                   that a check, a look-up or a name reads, and the checks of the arguments that
                   send nothing
  enums.py         IntEnum UnitOfMeasureId from the packaged unitsOfMeasure; never edited by
                   hand
  reference/       countries, regions, HS6Commodities, unitsOfMeasure and customsDistricts as
                   packaged
scripts/
  probe_census_figures.py  one run of 5 requests without a key to the Census Bureau's
                   international trade API, each sent once: the variable lists of its exports
                   and imports by HS code, then the HS10 exports to China and to Iceland and
                   the imports from China of August 2026; it keeps every answer but a
                   redirect's, which it names with where it pointed, stops at a refusal or a
                   redirect, records no fixture and sets the figures
                   beside GATS's recorded records of the same month
  record_partner_codes.py  one run of 8 requests with the key, each recorded once by core's
                   record through the package's client: Y1 through the imports, the re-exports
                   and the customs-district imports, CK, KT, 05, 13 and 16 through the exports
                   of August 2026; it records an empty answer and stops at a refusal
tests/
  conftest.py      also over_rate_limit, the gateway's 429 that no GATS recording holds, built
                   once for the tests of test_client.py and test_tasks.py that serve it, and
                   newer_lists, GATS's five lists each with one code that the packaged one lacks
  test_api.py      replay tests for the endpoint wrappers
  test_client.py   the client's wiring, the gateway's policy on a 429 through the client, and
                   the cache's paths and lifetimes
  test_lists.py    the list tasks answer the packaged lists without a call, GATS's own on
                   request and for a day, and the HS10 list live, then from the kept list
  test_live_count.py  the tests of test_live.py run offline in file order with every request
                   answered HTTP 503: four attempts each, the total its docstring states
  test_params.py   the packaged lists, the enum and the argument checks
  test_refresh_reference.py  the reference script's one Lists and its render-only run
  test_refresh_upstream.py   the snapshot script's own hooks on the kit of the FAS portal,
                   offline
  test_probe_census_figures.py  probe_census_figures.py's requests, its limit, its stops, its
                   reading and its comparison, on invented answers, offline
  test_record_partner_codes.py  record_partner_codes.py's recordings, its limit, its stops and
                   the files it writes, answered from memory, offline
  test_texts.py    the texts that name each quantity's unit field and the currency of a value,
                   the dated report, the notes of the probes, and no text that takes a parent
                   for the sum of its children
docs/
  upstream/        also openapi/, the GATS parts of the portal's document and the backend's
                   document, and OBSERVED.md, the notes by hand on what GATS does but never
                   documents
```
