"""Live smoke tests: skipped unless XIPPIOS_LIVE_TESTS=1 (conventions §10).

Each of the twenty-three tasks has a live smoke test: the six Census data tasks, the three
Census series and the three customs-district series, ``get_census_release_dates``, the three
UN Trade data tasks, ``get_un_release_dates`` and the six list tasks. The Census data tasks
ask for Iceland (``"IC"``), a listed partner with modest trade, so the nightly run stays
light, in the newest month of their flow's release list, which ``get_census_release_dates``
reads, so that a month just released is asked for the night after: the exports, re-exports and
their district and series forms take the exports list's newest month, the imports forms the
imports list's. The Census export series asks for the three months up to it, each other series
for the two. ``vintage`` of the exports and imports tasks and their Census series is a month's
release time as upstream writes it, a date and a time without a zone, and the re-export and
customs-district tasks and series leave it empty, since the list they read is another flow's,
as ``get_un_reexports`` does; ``get_census_release_dates`` carries its list's newest release as
``vintage``, and ``get_un_release_dates`` none, its feed being frozen. Both release-date
tasks are called with ``"X"`` and with ``"M"``. The UN Trade tasks ask for the
reporter-years the fixtures hold, all of statistical year 2019: Iceland's exports of chapter
03, Sao Tome and Principe's imports, Macau's re-exports, and Iceland's and Sao Tome and
Principe's years in the two release lists. The UN Trade feed is frozen, its newest release
dated 2021-01-18 as recorded on 2026-10-26, so these tests assert what the answers show,
codes from the packaged lists included, and never newer data. ``list_commodities`` fetches
the HS10 list live, one call of about 7.6 MB. One call each passes ``customs_district_id``
and the UN Trade ``partner_country_code``, each on an answer the client's cache holds, and the
``product_type`` of ``list_commodities``, on the HS10 list as the package keeps it for a day.
The five other list tasks, ``list_regions``, ``list_countries``, ``list_hs6_commodities``,
``list_units_of_measure`` and ``list_customs_districts``, are called with
``origin="upstream"``, since under ``"packaged"`` they send no request.

Three tests send through the ``api/`` wrappers, which check nothing, the requests that the
argument checks rest on, as ``docs/upstream/OBSERVED.md`` notes them: the unknown partner
``ZZ`` of the Census exports, which GATS answers with ``[]`` as it answers a listed partner
without trade, month 13 of the Census exports, an empty HTTP 404, and the unknown reporter
``ZZ`` of the UN Trade exports, ``[]``. The tasks send none of the three: they refuse month 13
before any request, and ``ZZ`` once GATS's own countries list, read for it, lacks it too.

The run sends 29 requests where the client's cache answers the repeated reads, the tests
sharing it: the 2 Census release lists, kept for an hour; 7 Census months, the exports,
imports and re-exports of the newest month and the four earlier months of the Census series,
whose newest month the cache holds; 6 customs-district months, the exports, imports and
re-exports of the newest month, which the call with ``customs_district_id`` and the district
series read from the cache, and of the month before it, which the district series ask for;
the HS10 list, kept for a day; the 2 UN Trade release lists and the 3 reporter-years, kept
for a day, which answer ``get_un_release_dates`` and the call with ``partner_country_code``
too; the 3 requests of the wrappers; and the 5 packaged lists, kept for a day, each of which
answers its comparison below and the test of its list task. Where every read is answered
within core's four attempts of a read, at most 116 are sent, four for each request, since
core retries a 5xx, a 429 or a transport failure of month 13 as of any read and its 404 only
ends the attempts, and where more than the cache's 300 s pass between a month's first read
and its next, the newest month of each series and the customs-district month of the filter's
call are sent again: 36 requests, at most 144. The cache keeps an answer of HTTP 200 alone,
so a read that fails for good is sent again by each later test that reads it, while a test
stops at its first failed read: where every request fails, each of the 35 tests, the 5
comparisons of the packaged lists among them, sends four attempts, 140 in all, as
``tests/test_live_count.py`` holds offline. An answer over the cache's 16 MiB is not stored,
so a test that reads its path twice sends it twice, but for the HS10 list, which the package
keeps whatever its size; where every answer stays within it, whatever the answers' statuses and
however long the run, no test sends more than four attempts for each path it reads, 61 paths
over the 35 tests, so no run sends more than 244.

Core's nightly comparison of the packaged lists fetches each list of ``LIVE_LISTS`` through
its wrapper, one keyed call each, and fails on a code gone, new or changed, naming the codes
and never a record (sdk-core ADR-0055), the signal to run ``/refresh-reference-data``. The
tests of the five list tasks hold the reading alone, so a code that GATS added fails none of
them. The tests record what they answered as test properties (``--junitxml`` shows them),
never a key. Core's testing plugin prints the run's requests as ``requests sent by the live
run: <n>``, every attempt counted: in the log of ``live.yml``, that line is the tests' part of
the count a release cites (``/release-prep``).
"""

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from xippios.core import NotFoundError, PackagedCodes, Result, ResultMeta
from xippios.core.testing.live import *  # noqa: F403
from xippios.usda.fas import Gateway

from xippios.usda.gats import api, tasks
from xippios.usda.gats.enums import UnitOfMeasureId
from xippios.usda.gats.models import ProductType
from xippios.usda.gats.params import (
    COUNTRIES,
    DISTRICTS,
    HS6_CODES,
    REGIONS,
    UNITS,
    validate_country_code,
)

LIVE_LISTS = {  # each packaged list compared, by its file reference/<name>.json
    "regions": (REGIONS, api.get_regions),
    "countries": (COUNTRIES, api.get_countries),
    "HS6Commodities": (HS6_CODES, api.get_hs6_commodities),
    "unitsOfMeasure": (UNITS, api.get_units_of_measure),
    "customsDistricts": (DISTRICTS, api.get_customs_districts),
}
NO_LIVE_LIST: dict[str, str] = {}  # every packaged list is compared

pytestmark = [pytest.mark.live, pytest.mark.anyio]

PARTNER = validate_country_code("IC", "partner_code")  # Iceland, in the packaged countries list
UNKNOWN = "ZZ"
"""A code that the packaged countries list lacks, the probes' partner and reporter."""
NEW_YORK = 10
"""The customs district of the filter's call where the month holds no district record."""
RELEASE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


def _month(year: int, month: int) -> str:
    """A month as the records' ``date`` and the release list write it: ``"202608"``."""
    return f"{year}{month:02d}"


def _before(year: int, month: int, months: int) -> tuple[int, int]:
    """The month ``months`` before ``year`` and ``month``, as its year and month."""
    index = year * 12 + month - 1 - months
    return index // 12, index % 12 + 1


async def _newest(product_type: ProductType) -> tuple[int, int]:
    """The newest month of the flow's Census release list, as its year and month.

    ``get_census_release_dates`` reads the list, which the client keeps for an hour, so only
    the first read of each flow sends a request.
    """
    listed = await tasks.get_census_release_dates_async(product_type)
    newest = max(r.statistical_year_month for r in listed.data)
    return int(newest[:4]), int(newest[4:])


def _vintage_is_a_release_time(vintage: str | None) -> None:
    assert vintage is not None
    assert RELEASE_TIME.match(vintage), vintage


def _published_naive(meta: ResultMeta) -> None:
    """``published_at`` is the time ``vintage`` names, without a zone, flagged naive."""
    assert meta.vintage is not None
    assert meta.published_at == datetime.fromisoformat(meta.vintage)
    assert meta.published_at_naive is True


def _no_vintage(meta: ResultMeta) -> None:
    """A task that reads another flow's release list states no release of its own data."""
    assert (meta.vintage, meta.published_at) == (None, None)


def _quota_is_the_gateways() -> None:
    snapshot = Gateway.policy.snapshot()
    assert snapshot is not None
    assert snapshot.limit == 1000


async def test_get_census_exports_live(record_property: Callable[[str, object], None]) -> None:
    """The exports list's newest month: the list, then the month."""
    year, month = await _newest(ProductType.X)
    result = await tasks.get_census_exports_async(PARTNER, year, month)
    assert result.data
    assert {(r.country_code, r.date) for r in result.data} == {(PARTNER, _month(year, month))}
    _vintage_is_a_release_time(result.meta.vintage)
    _published_naive(result.meta)
    _quota_is_the_gateways()
    record_property("month", _month(year, month))
    record_property("records", len(result.data))
    record_property("vintage", result.meta.vintage)


async def test_get_census_imports_live(record_property: Callable[[str, object], None]) -> None:
    """The imports list's newest month: the list, then the month."""
    year, month = await _newest(ProductType.M)
    result = await tasks.get_census_imports_async(PARTNER, year, month)
    assert result.data
    assert {(r.country_code, r.date) for r in result.data} == {(PARTNER, _month(year, month))}
    _vintage_is_a_release_time(result.meta.vintage)
    _published_naive(result.meta)
    _quota_is_the_gateways()
    record_property("month", _month(year, month))
    record_property("records", len(result.data))
    record_property("vintage", result.meta.vintage)


@pytest.mark.parametrize("product_type", [ProductType.X, ProductType.M], ids=["X", "M"])
async def test_get_census_release_dates_live(
    product_type: ProductType, record_property: Callable[[str, object], None]
) -> None:
    """Either list from the client's cache, whole and for its newest year."""
    result = await tasks.get_census_release_dates_async(product_type)
    months = [r.statistical_year_month for r in result.data]
    assert max(months) >= "202608"
    assert min(months) == "196701"
    assert months == sorted(months, reverse=True), "newest first"
    assert {r.product_type for r in result.data} == {product_type}
    _vintage_is_a_release_time(result.meta.vintage)
    _published_naive(result.meta)
    assert result.meta.vintage == max(r.release_time_stamp for r in result.data).isoformat()
    # The filter answers from the client's cache: no keyed call of its own.
    newest_year = months[0][:4]
    one_year = await tasks.get_census_release_dates_async(
        product_type, statistical_year_month=newest_year
    )
    year_months = [r.statistical_year_month for r in one_year.data]
    assert year_months == [month for month in months if month[:4] == newest_year]
    assert 1 <= len(year_months) <= 12
    record_property("latest", months[0])
    record_property("released", result.data[0].release_time_stamp.isoformat())


async def test_get_census_reexports_live(record_property: Callable[[str, object], None]) -> None:
    """The exports list's newest month, the list the re-exports read."""
    year, month = await _newest(ProductType.X)
    result = await tasks.get_census_reexports_async(PARTNER, year, month)
    assert {(r.country_code, r.date) for r in result.data} <= {(PARTNER, _month(year, month))}
    assert result.meta.endpoint == "GATSData_GetCensusReExports"
    _no_vintage(result.meta)
    record_property("month", _month(year, month))
    record_property("records", len(result.data))


async def test_get_census_export_series_live(
    record_property: Callable[[str, object], None],
) -> None:
    """The three months up to the exports list's newest: two data calls, the newest month and
    the list from the cache."""
    year, month = await _newest(ProductType.X)
    start_year, start_month = _before(year, month, 2)
    result = await tasks.get_census_export_series_async(
        PARTNER, start_year=start_year, start_month=start_month, end_year=year, end_month=month
    )
    assert result.data
    dates = [r.date for r in result.data]
    assert dates == sorted(dates), "month order, oldest first"
    assert set(dates) <= {_month(*_before(year, month, back)) for back in range(3)}
    assert {r.country_code for r in result.data} == {PARTNER}
    _vintage_is_a_release_time(result.meta.vintage)
    assert result.meta.endpoint == "GATSData_GetCensusExports"
    _published_naive(result.meta)
    record_property("records", len(result.data))
    record_property("months", sorted(set(dates)))
    record_property("vintage", result.meta.vintage)


async def test_get_census_import_series_live(
    record_property: Callable[[str, object], None],
) -> None:
    """The two months up to the imports list's newest: one data call, the newest month and
    the list from the cache."""
    year, month = await _newest(ProductType.M)
    start_year, start_month = _before(year, month, 1)
    result = await tasks.get_census_import_series_async(
        PARTNER, start_year=start_year, start_month=start_month, end_year=year, end_month=month
    )
    assert result.data
    dates = [r.date for r in result.data]
    assert dates == sorted(dates), "month order, oldest first"
    assert set(dates) <= {_month(start_year, start_month), _month(year, month)}
    assert {r.country_code for r in result.data} == {PARTNER}
    _vintage_is_a_release_time(result.meta.vintage)
    assert result.meta.endpoint == "GATSData_GetCensusImport"
    _published_naive(result.meta)
    record_property("records", len(result.data))
    record_property("months", sorted(set(dates)))
    record_property("vintage", result.meta.vintage)


async def test_get_census_reexport_series_live(
    record_property: Callable[[str, object], None],
) -> None:
    """The two months up to the exports list's newest: one data call, the newest month and
    the list from the cache. A month may hold no re-exports, so the records may be none."""
    year, month = await _newest(ProductType.X)
    start_year, start_month = _before(year, month, 1)
    result = await tasks.get_census_reexport_series_async(
        PARTNER, start_year=start_year, start_month=start_month, end_year=year, end_month=month
    )
    dates = [r.date for r in result.data]
    assert dates == sorted(dates), "month order, oldest first"
    assert {(r.country_code, r.date) for r in result.data} <= {
        (PARTNER, _month(start_year, start_month)),
        (PARTNER, _month(year, month)),
    }
    assert result.meta.endpoint == "GATSData_GetCensusReExports"
    _no_vintage(result.meta)
    record_property("records", len(result.data))
    record_property("months", sorted(set(dates)))


def _districts() -> set[int]:
    return {int(record[DISTRICTS.code]) for record in DISTRICTS.packaged.records}


@pytest.mark.parametrize(
    ("task", "flow", "endpoint"),
    [
        ("get_customs_district_exports", ProductType.X, "GATSData_GetCustomsDistrictsExports"),
        ("get_customs_district_imports", ProductType.M, "GATSData_GetCustomsDistrictsImports"),
        ("get_customs_district_reexports", ProductType.X, "GATSData_GetCustomsDistrictsReExports"),
    ],
    ids=["exports", "imports", "re_exports"],
)
async def test_customs_district_task_live(
    task: str,
    flow: ProductType,
    endpoint: str,
    record_property: Callable[[str, object], None],
) -> None:
    """The newest month of the list the task reads, the imports list for the imports."""
    year, month = await _newest(flow)
    result = await getattr(tasks, f"{task}_async")(PARTNER, year, month)
    assert {(r.country_code, r.date) for r in result.data} <= {(PARTNER, _month(year, month))}
    districts = {r.customs_district_id for r in result.data}
    assert districts <= _districts(), "every district is packaged"
    assert result.meta.endpoint == endpoint
    _no_vintage(result.meta)
    record_property("month", _month(year, month))
    record_property("records", len(result.data))
    record_property("districts", sorted(districts))


async def test_customs_district_id_live(record_property: Callable[[str, object], None]) -> None:
    """One district of the imports month the test before read: the month and the list from
    the cache, so the filter sends no request of its own."""
    year, month = await _newest(ProductType.M)
    whole = await tasks.get_customs_district_imports_async(PARTNER, year, month)
    district = next((r.customs_district_id for r in whole.data), NEW_YORK)
    result = await tasks.get_customs_district_imports_async(
        PARTNER, year, month, customs_district_id=district
    )
    assert result.data == [r for r in whole.data if r.customs_district_id == district]
    assert result.meta.request["customs_district_id"] == district
    record_property("district", district)
    record_property("records", len(result.data))


@pytest.mark.parametrize(
    ("task", "flow", "endpoint"),
    [
        (
            "get_customs_district_export_series",
            ProductType.X,
            "GATSData_GetCustomsDistrictsExports",
        ),
        (
            "get_customs_district_import_series",
            ProductType.M,
            "GATSData_GetCustomsDistrictsImports",
        ),
        (
            "get_customs_district_reexport_series",
            ProductType.X,
            "GATSData_GetCustomsDistrictsReExports",
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
async def test_customs_district_series_live(
    task: str,
    flow: ProductType,
    endpoint: str,
    record_property: Callable[[str, object], None],
) -> None:
    """The two months up to the newest of the list the task reads: one data call, the newest
    month and the list from the cache. A month may hold no re-exports, so the re-exports'
    records may be none."""
    year, month = await _newest(flow)
    start_year, start_month = _before(year, month, 1)
    result = await getattr(tasks, f"{task}_async")(
        PARTNER, start_year=start_year, start_month=start_month, end_year=year, end_month=month
    )
    if task != "get_customs_district_reexport_series":
        assert result.data
    dates = [r.date for r in result.data]
    assert dates == sorted(dates), "month order, oldest first"
    assert {(r.country_code, r.date) for r in result.data} <= {
        (PARTNER, _month(start_year, start_month)),
        (PARTNER, _month(year, month)),
    }
    districts = {r.customs_district_id for r in result.data}
    assert districts <= _districts(), "every district is packaged"
    assert result.meta.endpoint == endpoint
    _no_vintage(result.meta)
    record_property("records", len(result.data))
    record_property("months", sorted(set(dates)))
    record_property("districts", sorted(districts))


async def test_list_commodities_live(record_property: Callable[[str, object], None]) -> None:
    """The HS10 list, one request; the product type's call from the kept list."""
    result = await tasks.list_commodities_async(search="wheat")
    assert result.data
    assert all(
        "wheat" in f"{c.commodity_name} {c.commodity_description or ''}".casefold()
        for c in result.data
    )
    assert {c.product_type for c in result.data} <= {"X", "M", "T", "B"}
    assert (result.meta.vintage, result.meta.published_at) == (None, None)
    assert result.meta.endpoint == "GATSData_GetCommodities"
    imports = await tasks.list_commodities_async(product_type="M")
    assert imports.data
    assert {c.product_type for c in imports.data} == {"M"}
    record_property("records", len(result.data))
    record_property("imports", len(imports.data))


def _read_from_gats(result: Result[Any], codes: PackagedCodes) -> None:
    """``result`` is GATS's own list and not the packaged one: it says so in ``meta.request``,
    and ``meta.retrieved_at`` is later than the time the package fetched its list."""
    assert result.data
    assert result.meta.request["origin"] == "upstream"
    assert result.meta.retrieved_at > codes.packaged.fetched
    assert result.meta.endpoint == codes.packaged.endpoint
    assert (result.meta.vintage, result.meta.published_at) == (None, None)


async def test_list_regions_from_gats_live(
    record_property: Callable[[str, object], None],
) -> None:
    """GATS's own regions, the list that the comparison of the packaged one read."""
    result = await tasks.list_regions_async(origin="upstream")
    _read_from_gats(result, REGIONS)
    assert "R05" in {r.region_code for r in result.data}
    record_property("records", len(result.data))


async def test_list_countries_from_gats_live(
    record_property: Callable[[str, object], None],
) -> None:
    """GATS's own countries of a region that the packaged list holds, so that no look-up reads
    the regions list."""
    result = await tasks.list_countries_async(region_code="R05", origin="upstream")
    _read_from_gats(result, COUNTRIES)
    assert {c.region_code for c in result.data} == {"R05"}
    assert {"CA", "MX", "US"} <= {c.country_code for c in result.data}
    record_property("records", len(result.data))


async def test_list_hs6_commodities_from_gats_live(
    record_property: Callable[[str, object], None],
) -> None:
    """GATS's own HS6 codes of chapter 10, cereals."""
    result = await tasks.list_hs6_commodities_async(hs6_code="10", origin="upstream")
    _read_from_gats(result, HS6_CODES)
    assert all(c.hs6_code.startswith("10") for c in result.data)
    record_property("records", len(result.data))


async def test_list_units_of_measure_from_gats_live(
    record_property: Callable[[str, object], None],
) -> None:
    """GATS's own units of measure, kilograms among them."""
    result = await tasks.list_units_of_measure_async(origin="upstream")
    _read_from_gats(result, UNITS)
    assert UnitOfMeasureId.KILOGRAMS in {u.unit_of_measure_id for u in result.data}
    record_property("records", len(result.data))


async def test_list_customs_districts_from_gats_live(
    record_property: Callable[[str, object], None],
) -> None:
    """GATS's own customs districts, New York among them."""
    result = await tasks.list_customs_districts_async(origin="upstream")
    _read_from_gats(result, DISTRICTS)
    assert NEW_YORK in {d.customs_district_id for d in result.data}
    record_property("records", len(result.data))


UN_YEAR = 2019
"""The UN Trade feed's latest statistical year, as both release lists end on 2026-10-26."""


def _listed(codes: PackagedCodes) -> set[str]:
    """The codes of one of the packaged lists that ``params`` declares, as text."""
    return {str(record[codes.code]) for record in codes.packaged.records}


def _in_gats_vocabulary(records: list[Any]) -> None:
    """Every reporter, partner and HS6 code is a code of the packaged lists: GATS's own."""
    countries = _listed(COUNTRIES)
    assert {r.reporter_country_code for r in records} <= countries
    assert {r.partner_country_code for r in records} <= countries
    assert {r.hs6_code for r in records} <= _listed(HS6_CODES)


@pytest.mark.parametrize(
    ("task", "reporter_code", "hs6_code", "endpoint"),
    [
        ("get_un_exports", "IC", "03", "GATSData_GetUNTradeExports"),
        ("get_un_imports", "TP", None, "GATSData_GetUNTradeImports"),
        ("get_un_reexports", "MC", None, "GATSData_GetUNTradeReExports"),
    ],
    ids=["exports_IC_chapter_03", "imports_TP", "re_exports_MC"],
)
async def test_un_data_task_live(
    task: str,
    reporter_code: str,
    hs6_code: str | None,
    endpoint: str,
    record_property: Callable[[str, object], None],
) -> None:
    result = await getattr(tasks, f"{task}_async")(reporter_code, UN_YEAR, hs6_code=hs6_code)
    assert result.data
    assert {(r.year, r.reporter_country_code) for r in result.data} == {("2019", reporter_code)}
    if hs6_code is not None:
        assert all(r.hs6_code.startswith(hs6_code) for r in result.data)
    _in_gats_vocabulary(result.data)
    assert result.meta.endpoint == endpoint
    if task == "get_un_reexports":
        _no_vintage(result.meta)
    else:
        _vintage_is_a_release_time(result.meta.vintage)
        _published_naive(result.meta)
    record_property("records", len(result.data))
    record_property("vintage", result.meta.vintage)


async def test_un_partner_country_code_live(record_property: Callable[[str, object], None]) -> None:
    """Iceland's 2019 exports to the United States: the reporter-year the test before read,
    which the client keeps for a day, so the filter sends no request of its own."""
    whole = await tasks.get_un_exports_async("IC", UN_YEAR)
    result = await tasks.get_un_exports_async("IC", UN_YEAR, partner_country_code="US")
    assert result.data
    assert result.data == [r for r in whole.data if r.partner_country_code == "US"]
    assert result.meta.request["partner_country_code"] == "US"
    record_property("records", len(result.data))


@pytest.mark.parametrize(
    ("product_type", "reporter_code"),
    [(ProductType.X, "IC"), (ProductType.M, "TP")],
    ids=["X_IC", "M_TP"],
)
async def test_get_un_release_dates_live(
    product_type: ProductType,
    reporter_code: str,
    record_property: Callable[[str, object], None],
) -> None:
    """Either list from the client's cache, which the UN Trade data tests filled."""
    result = await tasks.get_un_release_dates_async(product_type, reporter_code=reporter_code)
    years = [r.statistical_year for r in result.data]
    assert str(UN_YEAR) in years
    assert years == sorted(years, reverse=True), "newest first"
    assert {(r.reporter_code, r.product_type) for r in result.data} == {
        (reporter_code, product_type)
    }
    assert (result.meta.published_at, result.meta.vintage) == (None, None)
    record_property("years", len(years))
    record_property("latest", years[0])
    record_property("released", result.data[0].release_time_stamp.isoformat())


async def test_an_unknown_partner_answers_the_empty_list_live(
    record_property: Callable[[str, object], None],
) -> None:
    """``ZZ`` through the exports wrapper in the exports list's newest month: GATS answers
    ``[]``, as for a listed partner without trade, which is why a task refuses a code that the
    countries list lacks, the packaged one and GATS's own, before any data request ("An unknown
    code answers the empty list")."""
    assert UNKNOWN not in _listed(COUNTRIES)
    year, month = await _newest(ProductType.X)
    answer = await api.get_census_exports(UNKNOWN, year, month)
    assert answer.payload == []
    record_property("month", _month(year, month))


async def test_month_13_answers_an_empty_404_live() -> None:
    """Month 13 through the exports wrapper: GATS answers HTTP 404 with an empty body, core's
    ``NotFoundError`` naming the method and path, sent once, which is why ``params`` refuses a
    month outside 1 to 12 before any request ("Month 0, month 13 and a year that is no number
    answer HTTP 404 with an empty body")."""
    year, _ = await _newest(ProductType.X)
    path = f"/api/gats/censusExports/partnerCode/{PARTNER}/year/{year}/month/13"
    with pytest.raises(NotFoundError) as info:
        await api.get_census_exports(PARTNER, year, 13)
    assert info.value.message == f"404 from GET {path}: Not Found"


async def test_an_unknown_reporter_answers_the_empty_list_live(
    record_property: Callable[[str, object], None],
) -> None:
    """``ZZ`` through the UN Trade exports wrapper for 2019: GATS answers ``[]``, as for a
    reporter-year without a release, which is why a task refuses a code that the countries list
    lacks, the packaged one and GATS's own, before any data request."""
    assert UNKNOWN not in _listed(COUNTRIES)
    answer = await api.get_un_trade_exports(UNKNOWN, str(UN_YEAR))
    assert answer.payload == []
    record_property("year", UN_YEAR)
