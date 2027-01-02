# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/) (pre-1.0: breaking changes bump the minor).

## [0.4.3] - 2027-01-02

### Added

- `list_regions`, `list_countries`, `list_hs6_commodities`, `list_units_of_measure` and
  `list_customs_districts` take `origin`, keyword-only: `"packaged"`, the default, answers from the
  list shipped with this version as before, without a request or a key, and `"upstream"` reads
  GATS's own list in one request, kept for a day, so that a code that GATS added since shows, with
  `meta.retrieved_at` the time of that read. Under `"upstream"` `list_countries` looks a
  `region_code` that the packaged list lacks up in GATS's own regions, so one call sends at most 2
  requests, and a `country_parent_code` in the countries that answer, and a code that GATS's list
  lacks too is refused with `UnknownCode`.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)

### Changed

- The docstring of `scripts/refresh_reference.py` says that the tasks check regions, country
  codes, HS6 codes and customs districts against the packaged lists, where it named a check of
  `params` that this version no longer has. The script fetches and writes as before.
  (https://github.com/xippios/sdk-usda-gats/issues/134)
- The README's paragraph of `live.yml` says what a run does where the upstream's gateway refuses
  its runner: it skips the tests and starts again on a new runner, and ends red after the third
  refusal in a row. (https://github.com/xippios/sdk-usda-gats/issues/126)
- The package depends on `xippios-core~=0.5.6`, its extras likewise, where 0.4.2 of the package
  took `~=0.5.0`, is updated to sdk-template v0.5.1, from v0.5.0, and applies conventions 1.35.
  It calls `PackagedCodes.look_up`, `UnknownCode.from_live_list` and `ParsedKeep` of core, which
  stand from 0.5.6 on, so an install that has an older core moves to 0.5.6 or later with this
  version.
  (https://github.com/xippios/sdk-template/releases/tag/v0.5.1,
  https://github.com/xippios/sdk-usda-gats/issues/119)
- The client keeps GATS's answer of `api.get_regions`, `api.get_countries`,
  `api.get_hs6_commodities`, `api.get_units_of_measure` and `api.get_customs_districts` for a day,
  where it kept it for 300 seconds, so that the list tasks under `origin="upstream"` read each list
  once a day.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)
- The refusal of a `region_code` or a `country_parent_code` that the packaged list lacks names
  `origin='upstream'`, by which `list_countries` looks a newer code up, and a list given as
  `region_code`, which kept no country, is refused like any value that is no text. An answer of
  `list_countries` without a record names the region it was asked for in `meta.names`, where it
  named none.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)
- The refusal of an ISO or GENC code given for a partner, a reporter or a parent explains that
  GATS's country codes are its own and names the GATS codes that it stands for and no other, so
  `"CHN"` names `CH` (China) and no longer `CN` (Comoros), close by its letters alone. `closest` of
  its `UnknownCode` is empty, where it held such codes, and nothing is sent for it, as before, but
  the release list that a UN Trade task reads to rank a code that several countries share.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/123)
- The Census and UN Trade data tasks and `get_un_release_dates` look a partner, a reporter, a
  customs district or a six-digit HS6 code that the packaged list lacks up in GATS's own list,
  which the process keeps a day, so that a code that GATS added after this version was built is
  admitted and named in `meta.names`, where 0.4.2 refused it. A code that GATS's list lacks too is
  refused with `UnknownCode` as before, now naming the closest codes of GATS's list and the day it
  was read, and the refusal of a period that GATS has not released names the list in which a newer
  code was looked up. Each list is one request more, so one call sends at most 3 requests in the
  Census month tasks, where it sent 2, 4 in the customs-district month tasks and the UN Trade data
  tasks, where it sent 2, 2 in `get_un_release_dates`, where it sent 1, and, where a series sent
  61 and 25 over MCP, 62 and 26 in the Census series and 63 and 27 in the customs-district series.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/123,
  https://github.com/xippios/sdk-usda-gats/issues/41)
- `list_commodities` asks GATS again for an HS10 list that failed its model, where it repeated the
  error for the rest of the day, and keeps a list that the client's cache does not hold, where each
  call fetched it again. The parsed list is kept for a day in core's `ParsedKeep`, so a call after
  the first sends, decodes and parses nothing.
  (sdk-core ADR-0075, https://github.com/xippios/sdk-usda-gats/issues/44)
- `list_commodities` refuses a `product_type` that no record carries with `UnknownCode`, a subclass
  of the `InvalidRequestError` that it raised. The message names the day on which the list was read
  and the closest types beside those that the records carry, and it says `Nothing was sent.` where
  the list was kept from an earlier call. Over HTTP the status stays 422, and the problem's `type`
  and `title` name `UnknownCode`.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/44)
- The package is tested with xippios-core 0.5.6 and xippios-usda-fas 0.1.1, where its tests ran
  with 0.5.0 and 0.1.0, and no answer changes with them.
  (https://github.com/xippios/sdk-usda-gats/issues/121)

### Removed

- `params.validate_partner_code`, `params.validate_reporter_code`, `params.validate_partner_month`
  and `params.validate_hs6_code`: `params.validate_country_code("CH", "partner_code")` checks a
  partner or a reporter against the packaged list, `params.validate_year` and
  `params.validate_month` a month, and `params.validate_hs6_prefix` the form of an HS6 code, which
  `params.HS6_CODES.check("hs6_code", "020130")` checks against the packaged list. The tasks look
  a code that the packaged list lacks up in GATS's own.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/123)

## [0.4.2] - 2026-12-28

### Added

- `get_customs_district_export_series`, `get_customs_district_import_series` and
  `get_customs_district_reexport_series` return one partner's trade by US customs district
  over a range of months, each record with its month and its district, as Python calls, MCP
  tools and HTTP routes. They take the arguments of the Census series and
  `customs_district_id`, send the release list's request and one per month under the same
  ceiling, 60 months and 24 on the MCP server by default, and leave `meta.vintage` empty, as
  the month tasks by district do. (https://github.com/xippios/sdk-usda-gats/issues/39,
  https://github.com/xippios/sdk-usda-gats/issues/100)

### Changed

- A caller sees no change. `CLAUDE.md`, the instructions for work on the package, takes in the
  three customs-district month series: the nine tasks that read another flow's release list,
  the tools that stay unpaged over MCP, the 22 tests on units that are marked to fail and the
  live run's 29 requests. (https://github.com/xippios/sdk-usda-gats/issues/104)
- A caller sees no change. The tests build the gateway's answer to a spent quota, its body
  and its three quota headers, once in `tests/conftest.py`, where `tests/test_client.py` held
  one copy and `tests/test_tasks.py` two. (https://github.com/xippios/sdk-usda-gats/issues/44)

### Fixed

- The README says what narrows a cut answer of each customs-district tool over MCP:
  `hs10_code` and `customs_district_id`, and for the three series fewer months too.
  `docs/upstream/OBSERVED.md` counts the 116 HS10 codes of the recorded re-exports, held by a
  test, and dates its note on the hourly quota by every recording, and three docstrings name
  the series tools and the filters they mean. No answer of the package changes.
  (https://github.com/xippios/sdk-usda-gats/issues/107,
  https://github.com/xippios/sdk-usda-gats/issues/109,
  https://github.com/xippios/sdk-usda-gats/issues/110,
  https://github.com/xippios/sdk-usda-gats/issues/111,
  https://github.com/xippios/sdk-usda-gats/issues/112,
  https://github.com/xippios/sdk-usda-gats/issues/116)

## [0.4.1] - 2026-12-05

### Added

- `list_countries` takes `country_parent_code`, named after GATS's `countryParentCode`, which
  keeps a parent and its children from the packaged list: `"AS"` gives AS, A2, CK, HM, KT and
  NF, and a child such as `"A2"` gives none. A code the packaged countries list lacks raises
  `UnknownCode` naming the closest, before anything is read. (sdk-core ADR-0061,
  https://github.com/xippios/sdk-usda-gats/issues/38)
- `get_census_release_dates` takes `since`, the `meta.vintage` of an earlier call, and keeps
  the months released strictly later after the one request:
  `get_census_release_dates("X", since="2026-09-03T08:00:00")` is August 2026 alone as
  recorded. A `since` with a time zone, or one that is no ISO date and time, raises
  `InvalidRequestError` before the request, and the MCP tool's cap note names the filter.
  (sdk-core ADR-0052, https://github.com/xippios/sdk-usda-gats/issues/43)

### Changed

- A caller sees no change. The nightly live run asks for the newest month of each Census
  flow's release list, where it asked for August 2026, calls both release-date tasks with
  `"M"` too and passes `customs_district_id`, `partner_country_code` and `product_type` once
  each, answered from the client's cache. It sends through the `api/` wrappers the three
  requests that the argument checks rest on, an unknown partner, month 13 and an unknown
  reporter: 26 requests, where it sent 23.
  (https://github.com/xippios/sdk-usda-gats/issues/30)
- The README and the partner check's docstring state what a parent and a region code answer
  in each Census flow as recorded for August 2026, in place of taking a parent for the sum
  of its children: `Y1` answers the imports, the re-exports and the customs-district imports
  under its own code, and `CK`, `KT`, `05`, `13` and `16` answer the exports with an empty
  list, which no call refuses. (https://github.com/xippios/sdk-usda-gats/issues/25)
- `get_census_release_dates` sets `meta.vintage` to the newest release time of the whole list
  as GATS prints it, `"2026-10-06T08:00:00"` for both lists as recorded, and
  `meta.published_at` to that time, naive and flagged, filtered or not, where both stayed
  empty. A caller passes it as `since` on the next call, while `get_un_release_dates` keeps
  both empty, its feed being frozen. (https://github.com/xippios/sdk-usda-gats/issues/43)
- The README's `## Scope` says why the XML form that GATS documents is not offered: it carries
  the records of the JSON answer, which the package reads already, as the maintainer decided
  on 2026-12-04. (https://github.com/xippios/sdk-usda-gats/issues/64)

### Fixed

- The README's paragraph on `--series-months` counts up to 25 requests for the 24 months the
  MCP server starts with, the release list among them unless the client keeps it, as the
  three series tools' descriptions do, where it counted 24, and up to 61 for 60 months. Its
  Pacing paragraph on the Census series counts up to 61 of the key's 1,000 requests per hour
  for 60 months too, where it counted 60.
  (https://github.com/xippios/sdk-usda-gats/issues/83,
  https://github.com/xippios/sdk-usda-gats/issues/94)

## [0.4.0] - 2026-11-28

### Added

- The three Census month tools, `usda_gats_get_census_exports`, `usda_gats_get_census_imports`
  and `usda_gats_get_census_reexports`, take `offset`, the rows of a cut answer already shown,
  and answer the rows after them from the client's cache, sending no request, so all 777 rows
  of exports to China in August 2026 can be read over MCP. The note of every page but the last
  names the `offset` to continue with. (sdk-core ADR-0047, https://github.com/xippios/sdk-usda-gats/issues/32)
- Every answer names the codes of its rows in `meta.names` by the packaged lists: partners
  and reporters, `{"country_code": {"CH": "China"}}`, customs districts, HS6 codes, the
  four unit ids, and a country's region and parent, and the tasks name the partner,
  reporter, district and full HS6 code a call asks for, so an answer without rows names
  them. A row's code that the packaged list lacks is left out of the names and said in
  `meta.notes`, so no answer is withheld for it. The names count in a tool's 64 KB, so a
  cut answer shows fewer rows: 70 of 2,377 where `usda_gats_get_un_imports` showed 200, 141
  for `usda_gats_get_un_exports` and 179 where the Census imports tool showed 185.
  (https://github.com/xippios/sdk-core/issues/478, https://github.com/xippios/sdk-usda-gats/issues/34)
- `usda_gats_list_hs6_commodities`, `usda_gats_list_commodities`,
  `usda_gats_get_census_release_dates` and `usda_gats_get_un_release_dates` take `offset`,
  the rows of a cut answer already shown, and answer the rows after them from the packaged
  list or the client's cache, sending no request. Every page carries its note, and the note
  of every page but the last names the `offset` to continue with. (https://github.com/xippios/sdk-core/issues/314, https://github.com/xippios/sdk-usda-gats/issues/32)

### Changed

- The tests that serve GATS's empty answer at a URL that no recording holds assert only what
  the call sent and what the task adds to the answer, never a whole field that rows would
  change, as sdk-core's conventions §10 allow. A caller sees no change.
  (https://github.com/xippios/sdk-usda-gats/issues/74)
- The README's `## Scope` states what of GATS the package wraps and what it leaves out: all
  nineteen operations of the snapshot, read as JSON, with every path parameter an argument of
  a task, and XML the one documented choice that a caller cannot make. The notes on what GATS
  does but never documents stand in `docs/upstream/OBSERVED.md`, each with its probe, the
  measures that left the tools' descriptions among them.
  (https://github.com/xippios/sdk-usda-gats/issues/27, https://github.com/xippios/sdk-usda-gats/issues/57, https://github.com/xippios/sdk-usda-gats/issues/64)
- The client's cache keeps every answer, where it kept five lists: a Census month for five
  minutes, core's default, the Census release lists for an hour as before, and every UN
  Trade answer and the HS10 list for a day, so a narrower filter on a month or a
  reporter-year already read sends no request. A month that Census revises within those
  five minutes keeps its earlier figures until the entry expires, and an answer larger than
  16 MiB, as India's 2016 UN Trade exports, is not stored. (sdk-core ADR-0061, https://github.com/xippios/sdk-usda-gats/issues/42, https://github.com/xippios/sdk-usda-gats/issues/57)
- A cut answer of the three series tools shows the newest rows, oldest first, where it
  showed the oldest, and its note names the rows shown, `showing rows 578 to 777 of 777`,
  and says that the rows shown are the newest. (sdk-core ADR-0047, https://github.com/xippios/sdk-core/issues/314, https://github.com/xippios/sdk-usda-gats/issues/32)
- A country code, a customs district id and a full HS6 code are checked by core's check of
  their packaged list, whose refusal names the list with its fetch date and the closest
  codes, a district's ids as integers in `UnknownCode.closest`, where they were text.
  (sdk-core ADR-0045, https://github.com/xippios/sdk-core/issues/313, https://github.com/xippios/sdk-core/issues/481)
- Every refusal of a call as given says `Nothing was sent.` after its first sentence: an
  unknown code, a year, a month, an HS10 or HS6 code of the wrong form, a code discontinued
  before the month, a range that runs backwards and the MCP adapter's refusal of an
  argument. The refusal of a shared ISO or GENC code that the UN Trade release list ranks
  says instead that the list was read, or asked for and not read, and that nothing else was
  sent. The classes are unchanged. (https://github.com/xippios/sdk-core/issues/481)
- `meta.retrieved_at` of the Census, district, series and UN Trade data tasks is the
  client's time of the answers, the oldest of the release list's and the data's, the time
  its entry was stored where core's cache answered it, where it read the time the answer's
  metadata was made. (https://github.com/xippios/sdk-core/issues/479)
- The three series tasks refuse a range over the ceiling in core's wording before the
  first request, naming the range, the ceiling, where the MCP server's is lower
  `--series-months`, and that nothing was sent, their class `InvalidRequestError` kept. A
  request after the first month that fails raises its error, its class kept, naming the
  months answered before it, and the series returns nothing. (https://github.com/xippios/sdk-core/issues/315, https://github.com/xippios/sdk-usda-gats/issues/33)
- The refusal before a request into api.data.gov's spent quota, which the package shares
  with every source that reads `DATA_GOV_API_KEY`, says `quota spent (` with the gateway's
  name as its source and no longer names the key's variable. The gateway now comes from
  `xippios-usda-fas`. (https://github.com/xippios/sdk-core/issues/485)
- The descriptions of the fifteen tools that passed 1,000 characters, the Census, district,
  series and UN Trade data tools, the two release-date tools and
  `usda_gats_list_commodities`, are their tasks' docstrings before `Args:`, each under the
  bound, and a tool whose call sends more than one request states the most it sends, retries
  counted. The text of each argument stands in the tool's input schema, the measures of
  GATS's answers in `docs/upstream/OBSERVED.md`, and no tool's text names a file of the
  repository that the installed package does not hold. (https://github.com/xippios/sdk-core/issues/485, https://github.com/xippios/sdk-usda-gats/issues/28, https://github.com/xippios/sdk-usda-gats/issues/71)
- A value or quantity without fractional digits is a JSON integer in the answers over MCP
  and HTTP, `16217` where it read `16217.0`. It stays a `Decimal` in Python. (https://github.com/xippios/sdk-core/issues/478)

### Breaking

- This release bundles the adoption of `xippios-core` 0.5.0 and the package's first
  dependency, on `xippios-usda-fas` 0.1.0, with the changes of its own interface and text
  that this section lists. It accepts the window that this left, from 2026-11-25 to this
  release, in which no release of the package installed beside the latest of the two:
  0.3.0 requires `xippios-core~=0.4.0`, so it installs beside neither `xippios-core` 0.5.0,
  released that day, nor `xippios-usda-fas` 0.1.0, released on 2026-11-26 and requiring
  `xippios-core~=0.5.0`. The window closes with this release, which installs beside both.
  (sdk-core ADR-0039, https://github.com/xippios/sdk-usda-gats/issues/77)
- Three filters take the name of upstream's field that they read, in Python, over MCP and
  over HTTP, and in `meta.request`: the UN Trade data tasks' `partner_code` is
  `partner_country_code`, `get_un_release_dates`' `year` is `statistical_year` and
  `get_census_release_dates`' `statistical_year` is `statistical_year_month`. The last takes
  text, a year such as `"2026"` or a month such as `"202608"`, and keeps the records whose
  `statisticalYearMonth` starts with it, so one month can now be asked for. (sdk-core ADR-0061, https://github.com/xippios/sdk-usda-gats/issues/57)
- The arguments that identify a record stay positional in the order of upstream's path, and
  every filter and every argument of the package's own, the series' four months among them,
  is keyword-only: `get_census_exports("CH", 2026, 8, hs10_code="02")`,
  `get_census_export_series("IC", start_year=2026, start_month=7, end_year=2026,
  end_month=8)`, `get_un_exports("IC", 2019, hs6_code="03")` and
  `list_countries(region_code="R05")`, where 0.3.0 took the same values by position. Over
  MCP and HTTP nothing changes, since a tool and a route take their arguments by name.
  (sdk-core ADR-0061, https://github.com/xippios/sdk-usda-esr/issues/60, https://github.com/xippios/sdk-usda-gats/issues/57)
- A period that GATS holds no data for answers the empty list with a note in `meta.notes`
  and sends no data request, where it raised an error: a Census month before 196701 in
  `get_census_exports`, `get_census_imports` and their series, which pass such months over,
  a UN Trade reporter-year that the flow's list lacks at or before its latest year in
  `get_un_exports` and `get_un_imports`, and in every Census task a month after the last of a
  discontinued code that is no other code's parent, the note keeping every word of the
  former refusal. A month or a year after the latest release is still refused with
  `NotFoundError`, which now says that the release list was read and no data was requested.
  (sdk-core ADR-0061, https://github.com/xippios/sdk-usda-esr/issues/88#issuecomment-7193147010, https://github.com/xippios/sdk-usda-gats/issues/57)
- `list_countries(region_code=...)` refuses a region that the packaged regions list lacks with
  `UnknownCode`, naming the closest regions, and `list_commodities(product_type=...)` refuses
  a product type that no record of the HS10 list carries with `InvalidRequestError`, naming
  the types it carries, at most 20 and then how many more, and saying that the list was read,
  where both answered an empty list. The comparison stays exact, so `"r05"` names `R05` and
  `"x"` names `X`. (sdk-core ADR-0045, https://github.com/xippios/sdk-usda-gats/issues/31, https://github.com/xippios/sdk-usda-gats/issues/69)
- The six tasks that read another flow's release list, `get_census_reexports`,
  `get_census_reexport_series`, the three customs-district tasks and `get_un_reexports`,
  leave `meta.vintage` and `meta.published_at` empty, where they held the release time of
  the Census or UN Trade exports or imports, which states no release of the data they
  answer. They still refuse a month or a reporter-year that the list lacks, and the refusal
  names the list that was read and the assumption that it holds for their data.
  (sdk-core ADR-0060, https://github.com/xippios/sdk-core/issues/474, https://github.com/xippios/sdk-usda-gats/issues/55)
- `tasks.mcp_apply_options`, the hook that applies `--series-months`, takes the parsed
  options alone and returns nothing, so the host's call that 0.3.0 gave,
  `tools.apply_options(tools.option_defaults(), server)`, raises `TypeError` and becomes
  `tools.apply_options(tools.option_defaults())`. The MCP server's instructions come from
  `tasks.MCP_INSTRUCTIONS`. (https://github.com/xippios/sdk-core/issues/476)
- The package depends on `xippios-core~=0.5.0`, its extras likewise, and on
  `xippios-usda-fas~=0.1.0`, is updated to sdk-template v0.5.0 and applies conventions
  1.30, its argument order (§2) and the empty vintage of another flow's list (§14) by the
  entries on the keyword-only filters and on the six tasks that read another flow's release
  list. (https://github.com/xippios/sdk-usda-gats/issues/57)
- `tasks.series_ceiling`, `tasks.set_series_ceiling`, `tasks.SERIES_MAX_MONTHS` and
  `tasks.MCP_SERIES_MAX_MONTHS` are removed, so a caller's use of any fails, and one
  `Ceiling` of core's, `tasks.SERIES`, holds the series' ceiling of 60 months in their place,
  24 on the MCP server and `--series-months` to set another: `SERIES.value` reads it and
  `SERIES.set(months)` sets it. (sdk-core ADR-0054, https://github.com/xippios/sdk-core/issues/315, https://github.com/xippios/sdk-usda-gats/issues/33)
- The fourteen endpoint wrappers under `api/` that returned their parsed records, such as
  `api.get_census_exports()` and `api.get_countries()`, return core's `Answer`, the records
  as its `payload` beside the time they were retrieved as its `retrieved_at`, as the five
  wrappers of the cached answers did already. A caller reads their `.payload`.
  (https://github.com/xippios/sdk-core/issues/479)

## [0.3.0] - 2026-11-21

### Added

- `xippios.usda.gats.mcp.build()` returns the read-only tool set that
  `xippios-usda-gats-mcp` serves, xippios-core's `ToolSet` with the caps of
  `tasks.MCP_CAPS` and the hooks of `--series-months`, so a host serves the same tools
  beside other sources' in one server and applies the 24-month ceiling as the entry point
  does. `ENV_VARS`, beside `SOURCE`, names the one variable the package reads,
  `DATA_GOV_API_KEY`, secret and required.
  (https://github.com/xippios/sdk-core/issues/245,
  https://github.com/xippios/sdk-template/issues/81)

### Changed

- The comment above `PathCaches` in `_client.py`, the client's cache with a lifetime per
  path, cites the public issue of sdk-core that declines such a lifetime while one source
  asks for it, where it named an item of an internal list. The docstrings of
  `scripts/refresh_upstream.py` and the paragraph it writes into `docs/upstream/FETCHED.md`
  say when and where the portal's Swagger document was found without naming who found it,
  and `FETCHED.md` takes that text at its next capture.
  (https://github.com/xippios/sdk-core/issues/48,
  https://github.com/xippios/sdk-usda-gats/issues/21)
- `get_census_release_dates`, `get_un_release_dates` and `list_commodities` report one
  `meta.retrieved_at` for the first fetch of their list and for every later answer from
  the client's cache, the time the entry was stored, where the first fetch reported a time
  read after the decode, a little later than its entry's.
  (https://github.com/xippios/sdk-core/issues/79)
- `xippios-usda-gats-mcp` names itself in its usage line and its errors, an out-of-range
  `--series-months 61` ending in `xippios-usda-gats-mcp: error: the series ceiling`, where
  they named the server, `xippios-usda-gats`. Its help says that `--allow-remote` changes
  nothing, since this read server is not held to loopback, where it offered to serve a
  write server beyond loopback. (https://github.com/xippios/sdk-core/issues/167)
- A tool's error answer sets `isError` on its result beside the text
  `error: <ErrorClass>: <message>`, a partner code the packaged list lacks as well as a
  `month` that is no integer, so a client tells a refusal from data without reading the
  text, where the flag was unset on every refusal.
  (https://github.com/xippios/sdk-core/issues/168)
- A refusal that points to a list task names its MCP tool too, so an agent calls the tool
  it is told of: an unknown partner code with no close code points to `list_countries`
  (over MCP, the tool `usda_gats_list_countries`), a customs district id the packaged list
  lacks to `list_customs_districts` (`usda_gats_list_customs_districts`) and a six-digit
  HS6 code it lacks to `list_hs6_commodities` (`usda_gats_list_hs6_commodities`), where
  each named the task alone. (https://github.com/xippios/sdk-core/issues/111)
- A route answers an argument that its schema refuses, a `year` of `abc`, a
  `product_type` of `Z` or a missing `month` say, as problem details before the task runs:
  HTTP 422, the title `InvalidRequestError` and the detail `<argument>: <message>`, which
  echoes no input, where FastAPI's own 422 listed its error details with the input.
  (https://github.com/xippios/sdk-core/issues/66)
- A refusal of a partner or reporter code, a six-digit HS6 code or a customs district id
  that the packaged lists lack ends with
  `If upstream added it since, the packaged list is out of date.`, where it ended
  `the packaged list needs a refresh (/refresh-reference-data)`, a command of the
  maintainers that an agent cannot run. (https://github.com/xippios/sdk-core/issues/111)
- Adopts sdk-template v0.3.4, from v0.3.2, with conventions 1.27 and no new core minor: the
  floor stays `xippios-core~=0.3.0`. The README lists the package's documents under
  `## Documents`, and `CLAUDE.md` holds the rules that `.claude/family.md` carried, which
  leaves with `/adopt-release`, citing sdk-core's decision records as `sdk-core ADR-NNNN`.
  Changelog entries are fragments under `changelog/`, the package's own decisions go into
  `docs/adr/` with the index that `scripts/adr_index.py` writes, and a pull request runs the
  organization's checks from `organization.yml`, where `gates.yml` was.
  (https://github.com/xippios/sdk-template/releases/tag/v0.3.4,
  https://github.com/xippios/sdk-usda-gats/issues/19)
- Adopts sdk-template v0.3.2, from v0.3.0.

### Fixed

- A Census or UN Trade release list that upstream answers with a 200 the package cannot
  read, no JSON or no list of releases, is asked for again on the next call, and so is
  the HS10 commodities list for a body that is no JSON, where the client's cache kept
  such an answer and raised the same `ValidationError` without a request for an hour, or
  for a day. (https://github.com/xippios/sdk-core/issues/122)

### Breaking

- The five wrappers of the answers the client caches,
  `api.get_census_export_data_release_info`, `api.get_census_import_data_release_info`,
  `api.get_un_trade_export_data_release_info`, `api.get_un_trade_import_data_release_info`
  and `api.get_commodities`, return xippios-core's `Answer`, the records as `payload` and
  the time of the answer as `retrieved_at`, where each returned a pair of the two. A
  caller that wrote `records, retrieved_at = await api.get_commodities()` writes
  `answer = await api.get_commodities()` and reads `answer.payload` and
  `answer.retrieved_at`. (https://github.com/xippios/sdk-usda-gats/pull/48)
- A tool refuses an argument that it does not declare before it runs, whatever its value:
  `usda_gats_list_countries` called with `serach` for `search` answers
  `error: InvalidRequestError: serach: Not an argument of this tool` and names the
  arguments it takes, where the argument was dropped and the tool answered all 322
  countries. (https://github.com/xippios/sdk-core/issues/84)
- Adopts sdk-template v0.4.0, from v0.3.4, with `core_version=0.4.0`. The package depends
  on `xippios-core~=0.4.0`, its extras likewise, and follows conventions 1.28.
  (https://github.com/xippios/sdk-template/releases/tag/v0.4.0,
  https://github.com/xippios/sdk-usda-gats/issues/47)

## [0.2.0] - 2026-10-28

The floor of this release is xippios-core 0.3.0 and sdk-template v0.3.0, with
conventions 1.22: it depends on `xippios-core~=0.3.0`, a breaking bound while core is
0.x. The Census data tasks and series and the UN Trade data tasks now set
`meta.published_at` to upstream's release time, kept without a zone; the packaged list
tasks take their `meta` from the packaged list; and the endpoint wrappers carry the
upstream operation names in snake case, while the twenty tasks, their MCP tools and
their HTTP routes keep their names. Two tasks gain a filter, `get_census_release_dates`
and `list_hs6_commodities`; the Census data tasks and series accept for every month the
parent codes GATS marks discontinued; and the client keeps the frozen UN Trade release
lists for a day.

### Added

- `get_census_release_dates(product_type, statistical_year=None)`: `statistical_year`
  keeps one year's months, newest first (2026 gives the eight months 202601 to 202608
  as recorded); a year the list lacks gives an empty list. The filter applies after the
  one request and is recorded in `meta.request`; the MCP tool's note on a cut list names
  it.
- `list_hs6_commodities(search=None, hs6_code=None)`: `hs6_code` keeps the packaged codes
  that start with it, 1 to 6 digits, as `list_commodities`' `hs10_code` does (`"0201"`
  gives the three codes of heading 0201); a prefix no code starts with gives an empty
  list. `meta.request` records it, and the MCP tool's note names it beside `search`.
  `params.validate_hs6_prefix` is its check.

### Changed

- Adopted xippios-core 0.3.0, sdk-template v0.3.0 and conventions 1.22 (conventions §15),
  the §2 name rule included: the nineteen endpoint wrappers and their fixture
  directories now carry the upstream operation name in snake case, without the
  `GATSData_` prefix every operation shares (conventions 1.22 §2, §10).
  `api.GATSData_GetCensusImport` is `api.get_census_import` in
  `api/get_census_import.py`, and `tests/fixtures/GATSData_GetUNTradeExports/` is
  `tests/fixtures/get_un_trade_exports/`. The tasks, the MCP tools and the HTTP routes
  are unchanged, and so is `meta.endpoint`, which keeps upstream's operation id; the CI
  fixture-cap step counts an exact move as a rename, ahead of the same fix in sdk-template.
- **Breaking:** depends on `xippios-core~=0.3.0` and its `mcp`, `http` and `testing`
  extras likewise; a core minor keeps no compatibility with the one before it while core
  is 0.x (conventions §12).
- The Census data tasks and series and the UN Trade data tasks set `meta.published_at` to
  the release record's `releaseTimeStamp`, kept without a zone as FAS prints it, with
  `meta.published_at_naive` set; `meta.vintage` keeps upstream's text. It was `None`.
- The five packaged `list_*` tasks take their `meta` from the packaged list:
  `meta.retrieved_at` is when the package fetched the list (the UTC time of the fetch,
  to the second) and `meta.vintage` is `None`; before, `vintage` held the fetch day and
  `retrieved_at` the time of the call. Every task's `meta.request` leaves out a filter
  left `None`.
- The UN Trade tasks are marked as a frozen series: their README status rows read
  "frozen, last release 2021-01-18" and their docstrings say so.
- The api.data.gov key, the gateway's documented answers and its hourly quota come from
  `xippios.core.data_gov`'s `Gateway`: one quota policy per process for
  `DATA_GOV_API_KEY`, shared with every package behind the gateway in that process, whose
  refusal before sending speaks for `api.data.gov`. `_client.policy` and
  `_client.stored_at` are gone (`Gateway.policy`, `client.get_answer`).
- A code the packaged lists lack is refused with core's `UnknownCode`, its message "... in
  the packaged <list> list (fetched <day>)"; `errors.UnknownCode`, `params.PackagedList`
  and `params.packaged_values` are gone (`xippios.core.UnknownCode`,
  `PackagedList.load(params.PACKAGE, name)`). On core's class `closest` is a tuple of
  `(code, name)` pairs, where it was a list, and `fetched` an aware `datetime`, where it
  was ISO text. A release-list refusal names when the list was fetched, from the cache or
  not.
- The sibling check is the template's: `.github/workflows/siblings.yml` runs
  `.github/scripts/check-siblings.sh`, which finds the siblings on PyPI itself;
  `scripts/check-siblings.sh` is gone. `CLAUDE.md` imports the family rules from
  `.claude/family.md`.
- The client keeps the two UN Trade release-date lists for a day, where it kept them for
  an hour with the Census ones: the UN Trade feed is frozen (statistical year 2019 its
  latest, 2021-01-18 its last release), so a UN task spends one request per flow per day
  on its list. A refusal from the cached UN list says it is kept for a day. The Census
  release lists stay at an hour (`_client.UN_RELEASE_DATES_TTL`,
  `_client.un_release_dates_cache`).
- `list_commodities` parses the HS10 list into records once for each day the client
  keeps it, where it parsed the 24,936 records on every search: the endpoint wrapper
  keeps the records beside the cache entry they came from and returns them for every
  answer from that entry; a new entry is parsed again. `meta.retrieved_at` is still the
  entry's stored time.
- The UN Trade tasks refuse an ISO or GENC code that several listed codes share naming
  first the codes the flow's release list holds as reporters: `get_un_exports("AUS",
  2019)` names `AS`, the code the UN data uses, before `A2`, where it named `A2` first.
  The recorded lists follow no rule on the codes (the parent reports for Australia and
  Norway, the child for France and Switzerland, both for Germany), so such a refusal
  reads the list first, which the task reads anyway, and still comes before the data
  request; when the list cannot be read (no key, a spent quota, the network) the refusal
  comes unranked, never as the list's error. Every other refusal still comes before any
  request, and the Census tasks keep the current code first.
  `params.validate_country_code` and `params.validate_reporter_code` take the
  `reporters` to rank by; `params.shared_three_letter_code` says when a value is such a
  code.
- The three Census series tasks' descriptions, the MCP tools' text, say that the entry
  point `xippios-usda-gats-mcp` starts the MCP server with a ceiling of 24 months, which
  its `--series-months` sets from 1 to 60, against 60 in Python and over HTTP; they said
  the MCP server starts with 24.
- The client's cache stores a body of up to 16 MiB (`_client.CACHE_MAX_BYTES`), twice
  core's default: the HS10 commodities list, 7.6 MB, sat less than 10 % under the
  default, and a list grown past it would no longer have been cached for the day.
- The five packaged lists (regions, countries, HS6 commodities, units of measure and
  customs districts) were refreshed from GATS on 2026-10-28, and no record changed: 15
  regions, 322 countries, 2,909 HS6 codes, 108 units and 53 customs districts, as
  before. Each file's `fetched` is now the UTC time of the fetch to the second, where it
  was a bare day; the refusals that name the list's fetch day name the new day.
  `enums.py` was re-rendered: `UnitOfMeasureId` keeps its name and its 108 members, and
  its docstring names the new day.

### Fixed

- The Census data tasks and series refused every code GATS marks discontinued for the
  months after its `discontinuedOn`, parent codes included, although GATS answers the
  parents recorded for current months: for 2026-08, `Y1` (Leeward-Windward Islands)
  holds every HS10 code of `AC` (Antigua and Barbuda) at no lower a value, and `AS`
  (Australia) answers the records of `A2` apart from the code. A parent, a code another
  record names as its `countryParentCode` (21 of them, 19 discontinued), now passes for
  every month. The seven discontinued codes that are no other code's parent (`D1`, `DA`,
  `GC`, `GE`, `RB`, `YE`, `YS`) are still refused after their month, and the refusal
  says so and names the code's own parent where it has one; `GC` answered 2026-08 with
  an empty list. The two-digit codes of region `R99`, `01` (Caribbean,nes) to `18`
  (ASEAN), are documented as passing; `01` and `18` answered 2026-08 with an empty list,
  which means no data. Eight recorded answers for 2026-08 back this, for `18`, `AS`,
  `A2`, `Y1`, `NF`, `AC`, `GC` and `01`, under `tests/fixtures/get_census_exports/`.

## [0.1.0] - 2026-10-26

### Added

- Scaffold from [sdk-template](https://github.com/xippios/sdk-template) v0.2.0: configured
  client for USDA FAS Global Agricultural Trade System, MCP server and FastAPI router wired
  to the task layer, test harness, CI, the nightly live tests and publishing.
- Upstream documentation snapshot in `docs/upstream/` (2026-10-25): the GATS part of
  the FAS Open Data Services Swagger 2.0 document as the portal loads it
  (`openapi/portal-document.json`) and as the API serves it itself
  (`openapi/backend-docs-v1.json`), nineteen `/api/gats/` operations each, the ESR and
  PSD paths left out. `FETCHED.md` records the full documents' sizes and sha256 and the
  pages that hold no documentation text.
- `scripts/refresh_upstream.py`: regenerates the snapshot reproducibly, stdlib only and
  without a key (`uv run scripts/refresh_upstream.py`); `Fetched` is the UTC time of the
  run.
- The api.data.gov gateway client (`_client.py`), in sdk-usda-psd's adopted shape:
  `X-Api-Key` from `DATA_GOV_API_KEY`, a self-imposed pace of 60 requests per minute,
  core's `QuotaPolicy` on the gateway's hourly quota (ADR-0010, ADR-0015), and `classify`
  for the gateway's `API_KEY_*`, `OVER_RATE_LIMIT` and `NOT_FOUND` answers with host-free
  messages. Core's response cache keeps the two Census release-date lists for an hour
  and the HS10 commodities list for a day, and nothing else (`cache_filter`).
- Endpoint wrappers for five GATS operations, named after the snapshot's operationIds:
  `GATSData_GetCountries`, `GATSData_GetCensusExportDataReleaseInfo`,
  `GATSData_GetCensusImportDataReleaseInfo`, `GATSData_GetCensusExports` and
  `GATSData_GetCensusImport`, with models from the recorded answers (`Country`,
  `DataReleaseInfo`, `CensusExport`, `CensusImport`; quantities and values `Decimal`) and
  `ProductType`, upstream's `productType` codes `X` (exports) and `M` (imports).
- Tasks `get_census_exports(partner_code, year, month, hs10_code=None)` and
  `get_census_imports(partner_code, year, month, hs10_code=None)`, as MCP tools
  `usda_gats_get_census_exports` and `usda_gats_get_census_imports` and HTTP routes: one
  partner and one month across every HS10 product. The arguments are checked before any
  call; the flow's release list (cached for an hour) refuses a month it lacks as
  `NotFoundError` naming the months released; `hs10_code` keeps the products whose code
  starts with it. `meta.vintage` is the month's release time from that list, as
  upstream states it (`"2026-10-06T08:00:00"` for 2026-08), the release that last
  revised the figures; for up to an hour after a release the cached list may still give
  the previous release's time. The month itself is in `meta.request`.
  `meta.published_at` stays `None`, since `ResultMeta` takes only an aware time and FAS
  states no zone. An empty list for a listed partner in a released month is an empty
  result. Over MCP both keep 200 rows or 64 KB with a note naming `hs10_code`
  (`tasks.MCP_CAPS`, ADR-0016).
- Task `get_census_release_dates(product_type)`, as MCP tool
  `usda_gats_get_census_release_dates` and HTTP route: the exports (`"X"`) or imports
  (`"M"`) release list, one record per month with the time of its latest release as
  upstream states it; a cache hit's stored time is `meta.retrieved_at`. Over MCP it
  keeps 200 rows or 64 KB, with a note that the rows shown are the newest months.
- The GATS countries list packaged as `reference/countries.json` (322 records, fetched
  2026-10-25) by `scripts/refresh_reference.py`, and `params.validate_partner_code`,
  which refuses a code the list lacks as `errors.UnknownCode`, an `InvalidRequestError`
  naming close codes, or example codes when none is close: GATS answers an unknown
  partner with an empty list.
  `params.validate_year`, `validate_month` and `validate_hs10_code` check the other
  arguments.
- `scripts/check-siblings.sh` and `.github/workflows/siblings.yml`: the ADR-0006 sibling
  proof, this wheel installed with xippios-usda-psd, xippios-usda-nass and
  xippios-usda-esr, all three from PyPI, as portions of the `xippios.usda` namespace;
  `PSD_REQUIREMENT`, `NASS_REQUIREMENT` and `ESR_REQUIREMENT` override each.
- Endpoint wrappers for nine more GATS operations: the reference lists
  `GATSData_GetRegions`, `GATSData_GetCommodities`, `GATSData_GetHS6Commodities`,
  `GATSData_GetUnitsOfMeasure` and `GATSData_GetCustomsDistricts`, and the data
  operations `GATSData_GetCensusReExports`, `GATSData_GetCustomsDistrictsExports`,
  `GATSData_GetCustomsDistrictsImports` and `GATSData_GetCustomsDistrictsReExports`,
  with models from the answers recorded on 2026-10-26 (`Region`, `Commodity`,
  `HS6Commodity`, `UnitOfMeasure`, `CustomsDistrict`, `CustomsDistrictExport`,
  `CustomsDistrictImport`; re-exports reuse `CensusExport`). `Commodity.end_dtate` keeps
  upstream's spelling `endDtate`; the padded seven-digit codes of product types `T` and
  `B` stay as sent. The HS10 commodities answer, 24,936 records, is committed whole as a
  fixture (8.4 MB).
- Four more lists packaged under `reference/` next to `countries.json`, fetched
  2026-10-26 from the recorded answers by `scripts/refresh_reference.py`:
  `regions.json` (15), `HS6Commodities.json` (2,909), `unitsOfMeasure.json` (108) and
  `customsDistricts.json` (53). `enums.UnitOfMeasureId`, an `IntEnum` of the unit ids 0
  to 107 rendered by core's `render_int_enums` (`KILOGRAMS = 47`; the name Crates of ids
  33 and 105 gives `CRATES_33` and `CRATES_105`).
- List tasks answering from the package without a call, as MCP tools
  `usda_gats_list_*` and HTTP routes: `list_regions()`, `list_countries(region_code=None,
  search=None)` (search on code, name, ISO and GENC code; over MCP whole, through a cap
  of 400 rows or 100,000 bytes), `list_hs6_commodities(search=None)` (search on code,
  name and description; over MCP 200 rows or 64 KB with a note naming `search`),
  `list_units_of_measure()` and `list_customs_districts()`. `meta.vintage` is the
  packaged fetch date.
- `list_commodities(search=None, hs10_code=None, product_type=None)`, as MCP tool
  `usda_gats_list_commodities`: the HS10 list, fetched live in one request and filtered
  after it (`search` on name and description, `hs10_code` a prefix, `product_type`
  exact). The client caches `/api/gats/commodities` for a day (`COMMODITIES_TTL`), the
  release-date lists still for an hour: `_client.cache` is `PathCaches`, a
  `CacheBackend` over one `MemoryCache` per TTL. On a hit `meta.retrieved_at` is the
  stored time.
- Tasks `get_census_reexports(partner_code, year, month, hs10_code=None)` and
  `get_customs_district_exports`, `get_customs_district_imports` and
  `get_customs_district_reexports(partner_code, year, month, hs10_code=None,
  customs_district_id=None)`, as MCP tools and HTTP routes, in the Census tasks' shape.
  The imports form checks the imports release list; the exports forms and, by
  assumption, the re-exports forms the exports list, since upstream publishes no
  re-export list; `meta.vintage` is that list's release time for the month.
  `customs_district_id` is checked against the packaged districts
  (`params.validate_customs_district_id`) and applied after the call. Over MCP 200 rows
  or 64 KB with notes naming the filters.
- `params.validate_partner_month`: the six Census data tasks refuse a partner code for a
  month after its `discontinuedOn`, naming the listed codes of the same name: `SZ`
  (Switzerland, 198712) for 2026-08 names `SR`; a month at or before it passes. An
  unknown partner code names an ISO or GENC code's partner code first (`CHN` leads to
  `CH` before `CN`), and the refusal without a close code points to `list_countries`.
  `errors.UnknownCode` words its message over the parameter and the list, so it serves
  `customs_district_id` too.
- Endpoint wrappers for the five UN Trade operations, named after the snapshot's
  operationIds: `GATSData_GetUNTradeExports`, `GATSData_GetUNTradeImports` and
  `GATSData_GetUNTradeReExports` (path parameters `reporterCode` and `year`, both text as
  the snapshot types them), and the release-date lists
  `GATSData_GetUNTradeExportDataReleaseInfo` and
  `GATSData_GetUNTradeImportDataReleaseInfo`, with models from the answers recorded on
  2026-10-26: `UNTradeRecord` (eleven fields, one record per partner and HS6 code, the
  same for all three flows) and `UNTradeDataReleaseInfo` (one record per reporter and
  statistical year, `statisticalYear` text). The client caches the two UN release lists
  for an hour with the Census ones.
- Tasks `get_un_exports`, `get_un_imports` and `get_un_reexports(reporter_code, year,
  partner_code=None, hs6_code=None)`, as MCP tools `usda_gats_get_un_*` and HTTP routes:
  one reporter and one statistical year across every partner and HS6 code, in GATS's own
  codes, nothing mapped onto another source's (ADR-0003). The UN Trade data is frozen
  upstream: as recorded on 2026-10-26 both release lists end with 2019, their newest
  release dated 2021-01-18. The arguments are checked first, the two country codes for
  membership only; the flow's UN release list then refuses a reporter-year it lacks as
  `NotFoundError` naming the reporter's listed years and the list's latest year. The
  imports task checks the imports list, the exports task and, by assumption, the
  re-exports task the exports list. `meta.vintage` is the reporter-year's
  `releaseTimeStamp` as upstream states it; `meta.published_at` stays `None`.
  `partner_code` (exact) and `hs6_code` (a prefix) apply after the one data request; over
  MCP 200 rows or 64 KB with a note naming both.
- Task `get_un_release_dates(product_type, reporter_code=None, year=None)`, as MCP tool
  `usda_gats_get_un_release_dates` and HTTP route: the UN exports (`"X"`) or imports
  (`"M"`) release list, filtered by reporter or year after the one request; a cache hit's
  stored time is `meta.retrieved_at`. Over MCP 200 rows or 64 KB with a note naming both
  filters. `ProductType`'s docstring now covers both programs' lists.
- `params.validate_country_code(code, param, reason=...)`, the countries-list membership
  check named by its parameter, which `validate_partner_code` (Census) and the new
  `validate_reporter_code` (UN Trade) call; `params.validate_hs6_code`, 1 to 6 digits, a
  full code from the packaged HS6 list, refused otherwise as `UnknownCode` naming the
  listed codes that share its leading digits (`"020119"` names `020110`, `020120`,
  `020130`). `UnknownCode` carries a reason per use (`errors.REPORTER_REASON`,
  `UN_PARTNER_REASON`, `HS6_REASON`), and the year message names both data series.
- Tasks `get_census_export_series`, `get_census_import_series` and
  `get_census_reexport_series(partner_code, start_year, start_month, end_year, end_month,
  hs10_code=None)`, as MCP tools `usda_gats_get_census_*_series` and HTTP routes: one
  partner over a range of months, one data request per month, oldest first, one after
  another at the client's pace, never concurrently. A call spans at most
  `tasks.series_ceiling()` months: 60 in Python and over HTTP (`tasks.SERIES_MAX_MONTHS`)
  and 24 over MCP by default (`tasks.MCP_SERIES_MAX_MONTHS`), where the MCP server's
  `--series-months MONTHS`, 1 to 60, sets another. The entry point `xippios-usda-gats-mcp`
  sets the MCP ceiling: core's `main` applies the option through the hooks
  `tasks.mcp_add_options` and `tasks.mcp_apply_options` (ADR-0014), which `mcp.py` passes
  as it passes `MCP_CAPS`, so a host that imports `xippios.usda.gats.mcp.server` and
  serves it another way keeps 60. The ceiling is process-wide, so a Python or HTTP call
  made inside an MCP server's process meets the MCP ceiling too: `tasks.series_ceiling()`
  reads it, `tasks.set_series_ceiling(months)` sets it and refuses anything but a whole
  number from 1 to 60 as `InvalidRequestError`, which stops the server at start with exit
  status 2. Every argument is checked before any call, the partner code through
  `validate_partner_month` for the start and the end month, so a code discontinued inside
  the range is refused; a start after the end, or a range longer than the ceiling, is
  `InvalidRequestError`, the latter naming the ceiling in force and, below 60, that it is
  the ceiling set for this process and that `--series-months` raises it. The flow's
  release list is fetched once (exports for exports and, by assumption, re-exports;
  imports for imports), and a range with a month the list lacks is refused whole as
  `NotFoundError` naming the first such month and the latest released, never trimmed.
  The records come back as one list in month order, `hs10_code` applied to every month, a
  month without trade adding nothing. `meta.vintage` is the newest release time among
  the range's months, as upstream states it; `meta.published_at` stays `None`. Over MCP
  200 rows or 64 KB with a note naming `hs10_code` and fewer months.
