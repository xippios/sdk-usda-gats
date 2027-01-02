# sdk-usda-gats — instructions for Claude Code

`xippios-usda-gats` wraps USDA FAS Global Agricultural Trade System as a typed Python client, an MCP server
and FastAPI routes, built on `xippios-core`. This file holds what an agent needs to work on
the package: what it wraps, its layout, its commands and what only it knows. The documents it
follows, sdk-core's conventions among them, are listed under
[`## Documents` in the README](README.md#documents); read them before you change a file. The
rules that no change breaks stand in `.claude/rules/never.md`, which Claude Code loads with
this file.

## What this package wraps

| | |
| --- | --- |
| Upstream | USDA FAS Global Agricultural Trade System, https://apps.fas.usda.gov/gats/default.aspx |
| API base URL | `https://api.fas.usda.gov` |
| Documentation | https://apps.fas.usda.gov/opendatawebV2/, snapshotted in `docs/upstream/` |
| Credentials | `DATA_GOV_API_KEY` from the environment, sent as the `X-Api-Key` header by the `Gateway` of `xippios.usda.fas`, the shared package of the FAS sources (`_client.auth` is `gateway.auth`); the key is api.data.gov's, shared by every package that reads it (sdk-core ADR-0032) |
| Rate limit | 60 requests per minute, burst 1; a self-imposed pace: upstream documents no per-second or per-minute limit (sdk-core ADR-0033); enforced client-side in `_client.py`. The hourly quota is the gateway's, 1,000 requests per rolling hour for the key (`x-ratelimit-limit` on every keyed answer recorded), shared by every package on the key: one `QuotaPolicy` per process, `Gateway.policy` of `xippios.usda.fas`, which once the quota is spent waits within 30 s or refuses before sending, a refusal that says `quota spent` and speaks for `api.data.gov` (sdk-core ADR-0032, sdk-core ADR-0033, sdk-core ADR-0037) |
| Response cache | core's `MemoryCache` with a lifetime per path prefix, `LIFETIMES` in `_client.py`, for every answer, by the maintainer's decision of 2026-11-26 (https://github.com/xippios/sdk-usda-gats/issues/57, part 7; sdk-core ADR-0061, decisions 9 and 11): core's default of 300 s for every path, so that a narrower filter on an answer already read and the next rows of a cut tool send no request; the two Census release-date lists for an hour, since every Census data task reads one of them before it asks for data, the re-exports tasks the exports' one; every UN Trade answer, its data and its two release-date lists, for a day, since that feed is frozen; the five lists that the package ships for a day, since their `list_*` tasks read GATS's own under `origin="upstream"` (sdk-core ADR-0074, decision 5); and the HS10 commodities list for a day, beside which core's `ParsedKeep` keeps its parsed records as long (`COMMODITIES` of `api/get_commodities.py`; sdk-core ADR-0075). `cache_max_bytes` is 16 MiB, twice core's default of 8 MiB, because the HS10 list, 7,592,916 bytes as recorded, sits 9.5 % under the default and would silently stop being cached if a refresh grew it past: the parsed records would still be kept, but the paged cap of its tool rests on the cache (sdk-core ADR-0040, decision 3; sdk-core ADR-0061, decision 9); `tests/test_client.py` fails once the recorded list passes 75 % of the bound. A larger answer, as one UN Trade reporter-year can be, is not stored, so a tool whose answer can pass the bound takes no paged cap: the UN Trade data tools, the three customs-district month tools, whose answer no list bounds under it, and the series |
| Write tools | no, this package is read-only |
| Depends on | `xippios-usda-fas~=0.1.0`, key `DATA_GOV_API_KEY`: a source package's task layer and its models only, never `api/` or `_client`, and this package's servers serve its own tasks, so an agent that wants that source's tools runs its server (sdk-core ADR-0021); a publisher's shared package's public names (sdk-core ADR-0065 decision 3). The package takes from it the api.data.gov gateway, `Gateway` and `API_KEY_ENV`, for `_client.py`, `REMAINING_HEADER` for the reference script, and the kit of the FAS portal, `Portal` and `shell_text` of `xippios.usda.fas.portal`, for the snapshot script (sdk-core ADR-0021, decision 6) |

The snapshot listed in `docs/upstream/FETCHED.md` is the reference for names, parameters and
semantics; a wrapper is never written from memory of the API.

## Upstream behaviour the package relies on

The snapshot types every answer as `object` and defines no schema, so what GATS does beyond
it, the answers' shapes, its empty answers and the gateway's refusals, is noted in
`docs/upstream/OBSERVED.md`, each note with the probe that showed it: its date, its operation
and the recording under `tests/fixtures/`, or the request where none was kept. This section
holds what the package does with it; `_client.classify` maps nothing of GATS's own.

- The arguments that identify a record are positional in the order of upstream's path, and
  every optional filter and every argument of the package's own is keyword-only (sdk-core
  ADR-0061, decision 5; https://github.com/xippios/sdk-usda-esr/issues/60, part 1):
  `get_census_exports("CH", 2026, 8, hs10_code="02")`, `get_census_export_series("IC",
  start_year=2026, start_month=7, end_year=2026, end_month=8)`, `get_un_exports("IC", 2019,
  partner_country_code="US")`, `get_census_release_dates("X", statistical_year_month="2026")`,
  `get_census_release_dates("X", since="2026-09-03T08:00:00")`,
  `list_countries(region_code="R05")` and `list_countries(country_parent_code="AS")`.
- No GATS operation takes a filter, so every filter selects records after the fetch, named
  after upstream's field that it reads (sdk-core ADR-0061, decision 2):
  `partner_country_code` reads `partnerCountryCode`, `statistical_year` `statisticalYear` and
  `country_parent_code` `countryParentCode`, each exactly, `statistical_year_month` is a
  prefix of `statisticalYearMonth`'s six digits, one year or one month, `hs10_code` and
  `hs6_code` a prefix of the code, and `since` keeps the months whose `releaseTimeStamp` is
  strictly later than the vintage it takes back, by core's `newer_than` with
  `params.validate_since`, which refuses a time with a zone, or a text that is no ISO date
  and time, before the request (conventions §4; sdk-core ADR-0061, decision 4). Three
  filters of the list tasks refuse a value that no record carries rather than answer an empty
  list, by core's `UnknownCode`: a `region_code` that the regions list lacks, a
  `country_parent_code` that the countries list lacks, and a `product_type` that no record of
  the HS10 list carries, once the list is read, naming the day of that read, the closest types
  and the four it carries
  (https://github.com/xippios/sdk-usda-gats/issues/31).
  A code, the region's among them, is checked as the next item says, and a prefix, a `search`
  or a year that matches no record answers the empty list:
  `list_hs6_commodities(hs6_code="9999")` and `get_census_release_dates("X",
  statistical_year_month="1966")`.
- Empty means empty: an unknown code answers `[]` as a listed partner without trade does, so
  a task refuses one with `UnknownCode` before it asks for data. A code that the packaged
  list holds costs no request. An ISO or GENC code is no code of GATS's own, so no list of
  codes is read for it, and the refusal names the GATS codes that it stands for, by core's
  hint (`tasks._check_country`). Any other code that the packaged list lacks is looked up in
  GATS's own list, one request, and core keeps that list a day for the process: a code that it
  holds goes on, named in `meta.names`, and one that it lacks too is refused, naming the day
  of that read and the closest codes of GATS's list (`tasks._look_up_country`,
  `tasks._look_up_district`, `tasks._look_up_hs6`; conventions §5; sdk-core ADR-0074;
  https://github.com/xippios/sdk-usda-gats/issues/41). `list_countries` does the same for its
  `region_code` (`tasks._look_up_region`) and its `country_parent_code` under
  `origin="upstream"` alone, by which the five tasks of the packaged lists answer from GATS's
  own. Under `"packaged"`, the default, it refuses such a code before any request, and the
  refusal names `origin='upstream'`. Every check that sends nothing comes before the first
  look-up, and every refusal before a request says `Nothing was sent.` A month 0 or 13 and a
  year that is no number, which GATS answers with an empty 404, never reach it.
- A parent code passes for every month, and so do the region codes `01` to `18`, for which
  the package assumes no member list. A parent answers under its own code, as recorded for
  August 2026: `Y1` through the exports, the imports, the re-exports and the customs-district
  imports, and `AS` with the exports of its child `A2`, while `CK`, `KT` and `NF` answered
  none and `HM` was not recorded, so no recording shows whether a parent's records are the
  sum of its children's; the region codes `01`, `05`, `13`, `16` and `18` answered the
  exports with the empty list (`docs/upstream/OBSERVED.md`, "A parent code answers under its
  own code" and "The region codes answer the empty list";
  https://github.com/xippios/sdk-usda-gats/issues/25). A code that the packaged list marks
  discontinued and that is no other code's parent holds no trade after its `discontinuedOn`:
  every Census task answers such a month with the empty list and `params.leaf_note`, sending
  no request but the look-up of a customs district that the packaged list lacks, which the
  note then names, the note keeping every word of the refusal it replaced, and a series passes
  the months over in its note (the maintainer's decision of 2026-11-26,
  https://github.com/xippios/sdk-usda-gats/issues/57, part 7). The UN Trade tasks check their
  codes for membership alone, in the packaged list and then in GATS's own, since the UN data
  keeps codes discontinued in 1987.
- GATS answers a month or a reporter-year it has not released with `[]`, so every data task
  reads a release list before the data (`tasks._release_of`, `tasks._un_release_of`).
  A period after the latest the list holds is refused with `NotFoundError` naming the latest,
  saying that the release list was read and no data requested (sdk-core ADR-0041, decision
  6). Every refusal by a release list, those of the next item too, names each code of the call
  that a packaged list lacks with the list of GATS's own in which it was looked up
  (`tasks._looked_up`). A period GATS holds no data for, a Census month before 196701 or a UN
  Trade reporter-year that the flow's list lacks at or before its latest year, answers the
  empty list with a note that names what the list holds and sends no data request (sdk-core
  ADR-0061, decision 6; https://github.com/xippios/sdk-usda-esr/issues/88#issuecomment-7193147010).
- Nine tasks read another flow's release list, since upstream publishes none for their data:
  `get_census_reexports` and `get_census_reexport_series` the Census exports list, the three
  customs-district month tasks and the three customs-district series the Census imports list
  for imports and the Census exports list for exports and re-exports, and `get_un_reexports`
  the UN Trade exports list. They leave `meta.vintage` and `meta.published_at` empty, as each
  docstring says (sdk-core ADR-0060, decisions 2 and 8), and keep refusing every month or
  reporter-year that the list lacks, the refusal naming the list read and the assumption that
  it holds for their data (the maintainer's decision of 2026-11-26,
  https://github.com/xippios/sdk-usda-gats/issues/57, part 6).
- `meta.vintage` of `get_census_exports`, `get_census_imports`, `get_un_exports`,
  `get_un_imports` and the Census exports and imports series is the `releaseTimeStamp` of the
  month or reporter-year in its list as upstream states it, the series' the newest among its
  months, and `meta.published_at` that time parsed, naive, with `meta.published_at_naive`
  set (sdk-core ADR-0041, decision 2): a release list records each month's latest release
  alone, so the vintage names the release that last revised the figures. That of
  `get_census_release_dates` is the newest `releaseTimeStamp` of the whole list, filtered or
  not, the text that `since` takes back, and `meta.published_at` that time, naive, while
  `get_un_release_dates` leaves both empty and takes no `since`, since the list of a frozen
  feed is no single release (sdk-core ADR-0041, decision 10).
- Which unit field goes with each quantity and the currency of each value are not settled:
  the descriptions, the record docstrings and the README keep their words on both, and the 22
  tests of `tests/test_texts.py` that ask for them stay strictly marked to fail until the
  comparison with the Census Bureau's figures stands, which waits for a Census key, since the
  Census API redirects a data request without one (`docs/upstream/OBSERVED.md`, "No Census
  figure says which unit or currency a record's figures carry";
  https://github.com/xippios/sdk-usda-gats/issues/26).
- Over MCP the three Census month tools without a district and the four tools whose answer a
  packaged list or the cache holds take a paged cap, the series keep their newest rows, and
  the three customs-district month tools and the UN Trade data tools stay unpaged, since no
  list bounds a district month under the cache's bound and one reporter-year can pass it
  (`tasks.MCP_CAPS`; sdk-core ADR-0061, decision 9).

## Layout

What this package adds to the family's tree, and its import path, stand in `docs/layout.md`,
imported here:

@docs/layout.md

## Commands

```bash
uv sync --all-extras
uv run pytest                      # offline, replays the fixtures
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pre-commit run --all-files
python3 -I scripts/adr_index.py --check   # the index matches the records in docs/adr/
uv run pytest -m live --tb=short --assert=plain   # needs XIPPIOS_LIVE_TESTS=1, DATA_GOV_API_KEY

uv run xippios-usda-gats-mcp   # stdio; add --http for streamable HTTP

uv run python scripts/record_partner_codes.py   # 8 keyed requests, each recorded once
uv run python scripts/probe_census_figures.py --keep <folder>   # at most 5, without a key
```

Neither script sends a run again: the recorder refuses a recording that stands, and the
probe a folder that holds a run, whose answers `--compare <folder>` sets beside the
recordings again without a request.

`.github/workflows/live.yml` runs the live tests nightly at 02:57 UTC, a time derived from
the slug so that sources sharing a key never start together, and on demand; a pull request never runs them.
Only its `uv run pytest -m live --tb=short --assert=plain` step sees the key, from the org secret `DATA_GOV_API_KEY`.
A run whose runner the upstream's gateway refuses skips that step, and the workflow starts
again as `README.md` says under Workflows. Such a run says nothing of the tests and is no
live evidence of a release (`/release-prep`, step 3).
Every live run takes `--tb=short --assert=plain`, since the log of `live.yml` is public:
the first keeps a failing test's frame arguments out of it, a raw upstream payload among
them, and the second the values a failed `assert` compares. A live test asserts on shapes
and counts, never on a raw payload. The Census tests ask for the newest month of the
release list that their task reads, so a month just released is asked for the night after, and
three tests send through the `api/` wrappers the requests that the argument checks rest on.
The docstring of `tests/test_live.py` says what a run of the tests sends, 29 requests where
the client's cache answers the repeated reads, and core's plugin prints the count at its end
as `requests sent by the live run: <n>`.

## Template updates

This repository is generated from sdk-template, at the tag `.copier-answers.yml` records. A
template release reaches it in a pull request of its own, with
`uvx --from 'copier>=9.19' copier update --defaults --vcs-ref=<tag>` (conventions §15). The
update never overwrites a file this package fills, those that `_skip_if_exists` lists in
sdk-template's [`copier.yml`](https://github.com/xippios/sdk-template/blob/main/copier.yml),
and sdk-template's
[CHANGELOG](https://github.com/xippios/sdk-template/blob/main/CHANGELOG.md) says, per
release, what to port into those by hand in the same pull request.

The update writes every other file it renders again, since they are the template's,
`.claude/rules/never.md` among them. This package keeps no text of its own in them, the
docstring of `mcp.py` included: its own words go into a file it fills. A line it has to
add to one, such as a dependency in `pyproject.toml`, the update carries into the new
render, silently where the release leaves the lines around it alone and as a conflict
where it changes them.

## USDA FAS Global Agricultural Trade System specifics

`_client.py` builds on the `Gateway` of `xippios.usda.fas` (sdk-core ADR-0032, decision 5;
sdk-core ADR-0065, decision 1), which holds what every source behind api.data.gov shares: the
`X-Api-Key` auth, the one `QuotaPolicy` per process on `x-ratelimit-*` and the `API_KEY_*`,
`OVER_RATE_LIMIT` and `NOT_FOUND` mappings with host-free messages, tested in the shared
package. `Gateway(SOURCE)` names no data path: GATS answers a month or a year without data
with `[]` and never with FAS's empty 404, so no answer of GATS's is the shared package's
`NoDataForYear`. `classify` asks `gateway.classify` first and maps nothing of GATS's own.

The series' ceiling is `tasks.SERIES`, core's one `Ceiling`: 60 months in Python and over
HTTP, 24 on the MCP server and `--series-months` to set another, its hooks
`tasks.mcp_add_options` and `tasks.mcp_apply_options`, which the tool set carries (sdk-core
ADR-0054, ADR-0063, decision 7).
