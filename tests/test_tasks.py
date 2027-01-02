"""Replay tests on recorded fixtures, at least one per task (conventions §10).

``/add-endpoint`` and ``/record-fixture`` add them. No recording holds a code that GATS added
after the package was built, so the tests of the look-up read ``newer_lists`` of ``conftest.py``,
GATS's recorded lists of codes with one record added to each in memory, and some give recorded
rows, or a recorded release list, such a code, as each of them says.
"""

import argparse
import inspect
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from xippios.core import (
    Ceiling,
    InvalidRequestError,
    NotFoundError,
    RateLimitError,
    ResultMeta,
    UnknownCode,
    ValidationError,
)
from xippios.core.client import cache_key
from xippios.core.mcp import build_parser, main
from xippios.core.testing import (
    CLOCK_SLACK,
    FixtureResponse,
    ReplayFixture,
    assert_time_between,
    load_fixture,
    mcp_call,
    sent_urls,
)

from xippios.usda.gats import tasks
from xippios.usda.gats._client import BASE_URL, cache, client
from xippios.usda.gats.mcp import run, server
from xippios.usda.gats.models import DataReleaseInfo, ProductType, UNTradeDataReleaseInfo

FIXTURES = Path(__file__).parent / "fixtures"
EXPORTS = "get_census_exports"
IMPORTS = "get_census_import"
EXPORT_RELEASES = "get_census_export_data_release_info"
IMPORT_RELEASES = "get_census_import_data_release_info"
EXPORT_RELEASES_URL = f"{BASE_URL}/api/gats/census/data/exports/dataReleaseDates"
IMPORT_RELEASES_URL = f"{BASE_URL}/api/gats/census/data/imports/dataReleaseDates"
CH_EXPORTS_URL = f"{BASE_URL}/api/gats/censusExports/partnerCode/CH/year/2026/month/8"
CH_IMPORTS_URL = f"{BASE_URL}/api/gats/censusImports/partnerCode/CH/year/2026/month/8"
RE_EXPORTS = "get_census_re_exports"
DISTRICT_EXPORTS = "get_customs_districts_exports"
DISTRICT_IMPORTS = "get_customs_districts_imports"
DISTRICT_RE_EXPORTS = "get_customs_districts_re_exports"
COUNTRY_LIST = "get_countries"
DISTRICT_LIST = "get_customs_districts"
HS6_LIST = "get_hs6_commodities"
COUNTRY_LIST_URL = f"{BASE_URL}/api/gats/countries"
DISTRICT_LIST_URL = f"{BASE_URL}/api/gats/customsDistricts"
HS6_LIST_URL = f"{BASE_URL}/api/gats/HS6Commodities"
IC_RE_EXPORTS_URL = f"{BASE_URL}/api/gats/censusReExports/partnerCode/IC/year/2026/month/8"
IC_DISTRICT_EXPORTS_URL = (
    f"{BASE_URL}/api/gats/customsDistrictExports/partnerCode/IC/year/2026/month/8"
)
IC_DISTRICT_IMPORTS_URL = (
    f"{BASE_URL}/api/gats/customsDistrictImports/partnerCode/IC/year/2026/month/8"
)
IC_DISTRICT_RE_EXPORTS_URL = (
    f"{BASE_URL}/api/gats/customsDistrictReExports/partnerCode/IC/year/2026/month/8"
)
DISTRICT_NOTE = (
    "filter by hs10_code, a full code or a prefix such as the chapter '02', or by "
    "customs_district_id, e.g. 10 (NEW YORK, N.Y.), to see the rest"
)
HS10_NOTE = "filter by hs10_code, a full code or a prefix such as the chapter '02', to see the rest"
RELEASE_DATES_NOTE = (
    "the list runs newest first, so the rows shown are the latest released months; "
    "200 months reach back more than sixteen years; filter by statistical_year_month, a "
    "year such as '1987' or a month such as '198706', to see the rest, or by since, the "
    "meta.vintage of an earlier call, to see the months released after it"
)
RELEASED_2026_08 = "2026-10-06T08:00:00"
"""``releaseTimeStamp`` of ``"202608"`` in both recorded release lists, as upstream wrote it."""
READ = "The release list was read and no data was requested."
"""What a refusal or a note after the read of a release list says was sent (conventions §5)."""
COUNTRIES_FETCHED = datetime(2026, 10, 28, 19, 22, 40, tzinfo=UTC)
"""When the packaged countries list was fetched, the time of an answer it alone gives."""
D1_2026_08 = (
    "partner_code 'D1' (Denmark) was discontinued in 198712 (discontinuedOn in GATS's "
    "countries list, packaged, fetched 2026-10-28) and is no other code's parent: it holds no "
    "trade after that month, so 2026-08 (202608) answers the empty list. Nothing was sent. "
    "Listed under the same name: 9U, DA (discontinued 198712)."
)
"""The note of a leaf's month after its last, every word of the refusal it replaced but
what the task answers (https://github.com/xippios/sdk-usda-gats/issues/57, part 7, way P2)."""


def _published_naive(meta: ResultMeta) -> None:
    """``published_at`` is the release time ``vintage`` names, parsed and kept without a
    zone as FAS prints it, with ``published_at_naive`` set (sdk-core ADR-0041, decision 2)."""
    assert meta.vintage is not None
    assert meta.published_at == datetime.fromisoformat(meta.vintage)
    assert meta.published_at.tzinfo is None
    assert meta.published_at_naive is True


def _no_vintage(meta: ResultMeta) -> None:
    """A task that reads another flow's release list states no release of its own data:
    ``vintage`` and ``published_at`` stay empty (sdk-core ADR-0060, decisions 2 and 8)."""
    assert (meta.vintage, meta.published_at, meta.published_at_naive) == (None, None, False)


def _json_number(value: object) -> bool:
    """A JSON number as an adapter writes a decimal: an integer where it has no fractional
    digits, else a float (sdk-core ADR-0067)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _recorded(endpoint: str, case: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = json.loads(
        load_fixture(FIXTURES / endpoint / f"{case}.json").response.body
    )
    return records


def _release_time(endpoint: str, month_code: str) -> object:
    """The month's ``releaseTimeStamp`` in the recorded release list, the text upstream sent."""
    (record,) = [r for r in _recorded(endpoint, "all") if r["statisticalYearMonth"] == month_code]
    return record["releaseTimeStamp"]


def test_get_census_exports(replay_fixture: ReplayFixture) -> None:
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    result = tasks.get_census_exports("CH", 2026, 8)
    assert len(result.data) == 777
    first = result.data[0]
    assert (first.hs10_code, first.value, first.quantity1) == (
        "0103910000",
        Decimal("20672.0"),
        Decimal("394.0"),
    )
    assert isinstance(first.value, Decimal)
    assert [r.hs10_code for r in result.data] == [
        r["hS10Code"] for r in _recorded(EXPORTS, "CH_2026_8")
    ], "every record, in upstream order"
    assert result.meta.source == "usda-gats"
    assert result.meta.endpoint == "GATSData_GetCensusExports"
    assert result.meta.request == {
        "partner_code": "CH",
        "year": 2026,
        "month": 8,
    }
    assert result.meta.vintage == RELEASED_2026_08 == _release_time(EXPORT_RELEASES, "202608")
    _published_naive(result.meta)
    assert {r.date for r in result.data} == {"202608"}, "the month is the records' own"
    assert result.meta.total is None
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    assert sent_urls(data) == [CH_EXPORTS_URL]


def test_get_census_imports(replay_fixture: ReplayFixture) -> None:
    releases = replay_fixture(IMPORT_RELEASES, "all")
    data = replay_fixture(IMPORTS, "CH_2026_8")
    result = tasks.get_census_imports("CH", 2026, 8)
    assert len(result.data) == 3294
    first = result.data[0]
    assert (first.hs10_code, first.cif_value, first.consumption_cif_value) == (
        "0106199195",
        Decimal("55310.0"),
        Decimal("1166564.0"),
    )
    assert isinstance(first.consumption_value, Decimal)
    assert result.meta.endpoint == "GATSData_GetCensusImport"
    assert result.meta.request == {
        "partner_code": "CH",
        "year": 2026,
        "month": 8,
    }
    assert result.meta.vintage == RELEASED_2026_08 == _release_time(IMPORT_RELEASES, "202608")
    _published_naive(result.meta)
    assert {r.date for r in result.data} == {"202608"}
    assert sent_urls(releases) == [IMPORT_RELEASES_URL]
    assert sent_urls(data) == [CH_IMPORTS_URL]


def test_vintage_is_the_months_release_time_as_upstream_states_it(
    replay_fixture: ReplayFixture,
) -> None:
    """The month's release record carries ``2026-10-06T08:00:00`` without a time zone:
    ``vintage`` is that text, the naive time written back with ``isoformat()``, and
    ``published_at`` the time itself, naive, with ``published_at_naive`` set (sdk-core
    ADR-0041, decision 2); the month itself is in ``meta.request``."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "CH_2026_8")
    result = tasks.get_census_exports("CH", 2026, 8)
    _published_naive(result.meta)
    assert (result.meta.request["year"], result.meta.request["month"]) == (2026, 8)
    releases = tasks.get_census_release_dates(ProductType.X)
    august = next(r for r in releases.data if r.statistical_year_month == "202608")
    assert august.release_time_stamp == datetime(2026, 10, 6, 8, 0)
    assert august.release_time_stamp.tzinfo is None
    assert result.meta.vintage == august.release_time_stamp.isoformat() == RELEASED_2026_08


@pytest.mark.parametrize("endpoint", [EXPORT_RELEASES, IMPORT_RELEASES])
def test_isoformat_gives_back_every_recorded_release_time(endpoint: str) -> None:
    """``vintage`` claims upstream's own text: for each of the 716 records of both lists,
    the parsed time written back with ``isoformat()`` is the text upstream sent."""
    records = _recorded(endpoint, "all")
    assert len(records) == 716
    for record in records:
        parsed = DataReleaseInfo.model_validate(record).release_time_stamp
        assert parsed.isoformat() == record["releaseTimeStamp"]


@pytest.mark.parametrize(
    ("hs10_code", "expected"),
    [("02", 26), ("0201", 3), ("0103910000", 1), ("99", 0)],
    ids=["chapter", "heading", "full_code", "no_match"],
)
def test_hs10_code_keeps_the_products_it_starts(
    replay_fixture: ReplayFixture, hs10_code: str, expected: int
) -> None:
    """A prefix keeps a chapter or a heading, a full ten-digit code one product; the
    filter applies after the one data request, which fetched every product."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    result = tasks.get_census_exports("CH", 2026, 8, hs10_code=hs10_code)
    assert len(result.data) == expected
    assert all(r.hs10_code.startswith(hs10_code) for r in result.data)
    recorded = [
        r for r in _recorded(EXPORTS, "CH_2026_8") if str(r["hS10Code"]).startswith(hs10_code)
    ]
    assert [r.hs10_code for r in result.data] == [r["hS10Code"] for r in recorded]
    assert result.meta.request["hs10_code"] == hs10_code
    assert result.meta.vintage == RELEASED_2026_08
    assert sent_urls(data) == [CH_EXPORTS_URL], "the filter is not sent upstream"


def test_hs10_code_filters_imports_too(replay_fixture: ReplayFixture) -> None:
    replay_fixture(IMPORT_RELEASES, "all")
    replay_fixture(IMPORTS, "CH_2026_8")
    result = tasks.get_census_imports("CH", 2026, 8, hs10_code="02")
    assert [r.hs10_code for r in result.data] == ["0208100000", "0208902500"]
    one = tasks.get_census_imports("CH", 2026, 8, hs10_code="0106199195")
    assert len(one.data) == 1
    assert one.data[0].value == Decimal("1111254.0")


def test_the_release_list_is_fetched_once_for_two_task_calls(
    replay_fixture: ReplayFixture,
) -> None:
    """The client caches the release list for an hour: the second call of the task sends
    only its data request, and its ``meta.retrieved_at`` is the oldest of its two reads,
    the time the cache stored the release list (conventions §4)."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    first = tasks.get_census_exports("CH", 2026, 8)
    second = tasks.get_census_exports("CH", 2026, 8, hs10_code="02")
    assert releases.call_count == 1
    assert data.call_count == 1, "the month is the cache's on the second call"
    assert sent_urls(data) == [CH_EXPORTS_URL]
    entry = cache.get(cache_key("GET", httpx.URL(EXPORT_RELEASES_URL)))
    assert entry is not None
    stored = datetime.fromtimestamp(entry.stored_at, UTC)
    assert first.meta.retrieved_at == second.meta.retrieved_at == stored, (
        "the oldest read of each call: the release list, stored at the first call"
    )


def test_release_dates_from_the_cache_carry_the_time_they_were_stored(
    replay_fixture: ReplayFixture,
) -> None:
    """Conventions §4: on a cache hit ``retrieved_at`` is when the entry was stored."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "CH_2026_8")
    tasks.get_census_exports("CH", 2026, 8)
    entry = cache.get(cache_key("GET", httpx.URL(EXPORT_RELEASES_URL)))
    assert entry is not None
    result = tasks.get_census_release_dates(ProductType.X)
    assert releases.call_count == 1
    assert result.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)


def test_the_first_fetch_of_a_cached_list_reports_the_time_it_was_stored(
    replay_fixture: ReplayFixture,
) -> None:
    """A miss and the hits it answers report one ``retrieved_at``, the time the entry was
    stored, for each of the five cached answers' tasks: core reads the clock once for both
    (https://github.com/xippios/sdk-core/issues/79), where the miss reported a time read
    after the decode, later than the entry's."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(IMPORT_RELEASES, "all")
    replay_fixture("get_un_trade_export_data_release_info", "all")
    replay_fixture("get_un_trade_import_data_release_info", "all")
    commodities = replay_fixture("get_commodities", "all")
    calls: list[Callable[[], Any]] = [
        lambda: tasks.get_census_release_dates(ProductType.X),
        lambda: tasks.get_census_release_dates(ProductType.M),
        lambda: tasks.get_un_release_dates(ProductType.X),
        lambda: tasks.get_un_release_dates(ProductType.M),
        lambda: tasks.list_commodities(hs10_code="0201"),
    ]
    for call in calls:
        miss = call().meta.retrieved_at
        hit = call().meta.retrieved_at
        assert miss == hit
    assert commodities.call_count == 1


def test_a_release_list_that_is_not_json_is_asked_again(respx_mock: respx.MockRouter) -> None:
    """NOT RECORDED: a 200 whose body is no JSON, a body of no shape GATS sends, to show
    what the client's cache does with it (conventions §10, kind 5). Core stores an answer once it
    decoded, so the next call asks upstream again
    (https://github.com/xippios/sdk-core/issues/122), where the cache answered the same
    error without a request until its entry expired, an hour for a release list."""
    route = respx_mock.get(EXPORT_RELEASES_URL).mock(
        return_value=httpx.Response(
            200, text="<html>maintenance</html>", headers={"content-type": "text/html"}
        )
    )
    for _ in range(2):
        with pytest.raises(ValidationError, match="is not JSON"):
            tasks.get_census_release_dates(ProductType.X)
    assert route.call_count == 2
    assert cache.get(cache_key("GET", httpx.URL(EXPORT_RELEASES_URL))) is None


def test_a_listed_partner_without_trade_is_an_empty_result(
    replay_fixture: ReplayFixture,
) -> None:
    """Recorded: Bouvet Island (``BV``) in August 2026 answers 200 with ``[]``. The month
    is released and the code listed, so empty means empty, not an error."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "no_data_valid_partner")
    result = tasks.get_census_exports("BV", 2026, 8)
    assert result.data == []
    assert result.meta.vintage == RELEASED_2026_08, "the month's release, data or none"
    _published_naive(result.meta)
    assert result.meta.request == {
        "partner_code": "BV",
        "year": 2026,
        "month": 8,
    }
    assert sent_urls(data) == [
        f"{BASE_URL}/api/gats/censusExports/partnerCode/BV/year/2026/month/8"
    ]


def test_a_month_not_released_yet_is_not_found(replay_fixture: ReplayFixture) -> None:
    """GATS answers 2035-01 with 200 ``[]`` (``future_month.json``); the release list ends
    at 202608, so the task refuses it without the data request."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "future_month")
    with pytest.raises(NotFoundError) as info:
        tasks.get_census_exports("CH", 2035, 1)
    message = info.value.message
    assert message.startswith("GATS has no Census exports for 203501: it is not released yet")
    assert "the latest exports month released is 202608" in message
    assert "716 months, 196701 to 202608" in message
    assert f"so the package checks the release list first. {READ} It was fetched at " in (
        message
    ), "what was sent, and when the list came from the wire (way P2)"
    assert "api.fas.usda.gov" not in message
    assert (releases.call_count, data.call_count) == (1, 0)


@pytest.mark.parametrize(
    ("task", "release_list", "flow", "year", "month"),
    [
        (tasks.get_census_imports, IMPORT_RELEASES, "imports", 1966, 12),
        (tasks.get_census_exports, EXPORT_RELEASES, "exports", 1966, 1),
        (tasks.get_census_exports, EXPORT_RELEASES, "exports", 1000, 1),
    ],
    ids=["imports_196612", "exports_196601", "exports_100001"],
)
def test_a_month_before_the_data_is_the_empty_list_with_a_note(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    release_list: str,
    flow: str,
    year: int,
    month: int,
) -> None:
    """Both Census lists begin at 196701, so a month before it is a period GATS holds no
    data for: the task answers the empty list with a note that names what the release list
    holds, and sends no data request, as the maintainer decided for the sources behind the
    gateway (https://github.com/xippios/sdk-usda-esr/issues/88#issuecomment-7193147010;
    sdk-core ADR-0061, decision 6). No data route is mounted, so a data request would fail."""
    operation = {
        "exports": "GATSData_GetCensusExportDataReleaseInfo",
        "imports": "GATSData_GetCensusImportDataReleaseInfo",
    }[flow]
    releases = replay_fixture(release_list, "all")
    result = task("CH", year, month)
    code = f"{year:04d}{month:02d}"
    assert result.data == []
    assert result.meta.notes == [
        f"GATS holds no Census {flow} for {code}: {operation} lists 716 months, 196701 to "
        f"202608, and not this one. {READ}"
    ]
    assert result.meta.request == {"partner_code": "CH", "year": year, "month": month}
    assert (result.meta.vintage, result.meta.published_at) == (None, None), "no release"
    entry = cache.get(cache_key("GET", httpx.URL(sent_urls(releases)[0])))
    assert entry is not None
    assert result.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)
    assert respx_mock.calls.call_count == 1, "the release list alone"


@pytest.mark.anyio
async def test_a_month_before_the_data_over_mcp_and_http(replay_fixture: ReplayFixture) -> None:
    """The tool and the route answer the empty list with the note, where they answered
    ``NotFoundError`` and a 404."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    replay_fixture(EXPORT_RELEASES, "all")
    arguments: dict[str, str | int] = {"partner_code": "CH", "year": 1966, "month": 12}
    payload = await mcp_call(server, "usda_gats_get_census_exports", arguments)
    assert payload["data"] == []
    assert payload["meta"]["notes"][0].startswith("GATS holds no Census exports for 196612:")
    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).get("/usda-gats/get_census_exports", params=arguments)
    assert response.status_code == 200, response.text
    assert response.json()["data"] == []
    assert response.json()["meta"]["notes"] == payload["meta"]["notes"]


def test_a_refusal_from_the_cached_list_says_when_it_was_fetched(
    replay_fixture: ReplayFixture,
) -> None:
    """Within the hour a cached list can lag a new release; the refusal says so."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "CH_2026_8")
    tasks.get_census_exports("CH", 2026, 8)
    with pytest.raises(NotFoundError) as info:
        tasks.get_census_exports("CH", 2026, 9)
    message = info.value.message
    assert "203501" not in message
    assert "for 202609: it is not released yet" in message
    assert " UTC and is kept for an hour" in message
    assert f"{READ} It was fetched at " in message


def test_arguments_are_checked_before_any_request(respx_mock: respx.MockRouter) -> None:
    """respx is active with no routes mounted, so any upstream call would fail loudly."""
    for month in (0, 13):
        with pytest.raises(InvalidRequestError, match="month must be a whole number from 1"):
            tasks.get_census_exports("CH", 2026, month)
        with pytest.raises(InvalidRequestError, match="month must be a whole number from 1"):
            tasks.get_census_imports("CH", 2026, month)
    with pytest.raises(InvalidRequestError, match="four-digit year"):
        tasks.get_census_exports("CH", 26, 8)
    with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits"):
        tasks.get_census_exports("CH", 2026, 8, hs10_code="02.01")
    with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits"):
        tasks.get_census_imports("CH", 2026, 8, hs10_code="01039100001")
    with pytest.raises(InvalidRequestError, match='product_type must be "X" \\(exports\\)'):
        tasks.get_census_release_dates("Q")  # type: ignore[arg-type]
    for task in DATA_TASKS[2:]:  # get_census_reexports and the three district month tasks
        with pytest.raises(InvalidRequestError, match="partner_code must be a two-character"):
            task(1, 2026, 8)
        with pytest.raises(InvalidRequestError, match="month must be a whole number from 1"):
            task("IC", 2026, 0)
        with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits"):
            task("IC", 2026, 8, hs10_code="03.04")
    assert respx_mock.calls.call_count == 0


DATA_TASKS: list[Callable[..., Any]] = [
    tasks.get_census_exports,
    tasks.get_census_imports,
    tasks.get_census_reexports,
    tasks.get_customs_district_exports,
    tasks.get_customs_district_imports,
    tasks.get_customs_district_reexports,
]
DISTRICT_TASKS = DATA_TASKS[3:]

_MONTH = "partner_code: str, year: int, month: int, *, hs10_code: str | None = None"
_RANGE = (
    "partner_code: str, *, start_year: int, start_month: int, end_year: int, end_month: int, "
    "hs10_code: str | None = None"
)
_UN = (
    "reporter_code: str, year: int, *, partner_country_code: str | None = None, "
    "hs6_code: str | None = None"
)
_PRODUCT_TYPE = "product_type: xippios.usda.gats.models.ProductType"
_ORIGIN = "origin: Literal['packaged', 'upstream'] = 'packaged'"
CALL_FORMS = {
    "get_census_exports": f"({_MONTH})",
    "get_census_imports": f"({_MONTH})",
    "get_census_reexports": f"({_MONTH})",
    "get_customs_district_exports": f"({_MONTH}, customs_district_id: int | None = None)",
    "get_customs_district_imports": f"({_MONTH}, customs_district_id: int | None = None)",
    "get_customs_district_reexports": f"({_MONTH}, customs_district_id: int | None = None)",
    "get_census_export_series": f"({_RANGE})",
    "get_census_import_series": f"({_RANGE})",
    "get_census_reexport_series": f"({_RANGE})",
    "get_customs_district_export_series": f"({_RANGE}, customs_district_id: int | None = None)",
    "get_customs_district_import_series": f"({_RANGE}, customs_district_id: int | None = None)",
    "get_customs_district_reexport_series": f"({_RANGE}, customs_district_id: int | None = None)",
    "get_census_release_dates": (
        f"({_PRODUCT_TYPE}, *, statistical_year_month: str | None = None, since: str | None = None)"
    ),
    "get_un_exports": f"({_UN})",
    "get_un_imports": f"({_UN})",
    "get_un_reexports": f"({_UN})",
    "get_un_release_dates": (
        f"({_PRODUCT_TYPE}, *, reporter_code: str | None = None, "
        "statistical_year: int | None = None)"
    ),
    "list_commodities": (
        "(*, search: str | None = None, hs10_code: str | None = None, "
        "product_type: str | None = None)"
    ),
    "list_countries": (
        "(*, region_code: str | None = None, search: str | None = None, "
        f"country_parent_code: str | None = None, {_ORIGIN})"
    ),
    "list_customs_districts": f"(*, {_ORIGIN})",
    "list_hs6_commodities": (
        f"(*, search: str | None = None, hs6_code: str | None = None, {_ORIGIN})"
    ),
    "list_regions": f"(*, {_ORIGIN})",
    "list_units_of_measure": f"(*, {_ORIGIN})",
}
"""The arguments of each task, its return left out: those that identify a record positional
in the order of upstream's path, every filter and every argument of the package's own
keyword-only, the four filters that read a field named after it, the Census list's
``since``, a vintage taken back, and the ``origin`` of the five packaged lists (sdk-core
ADR-0061, decisions 2, 4 and 5, and ADR-0074, decision 5;
https://github.com/xippios/sdk-usda-esr/issues/60, part 1)."""


@pytest.mark.parametrize("name", sorted(CALL_FORMS))
def test_a_task_takes_its_identifying_arguments_by_position_and_its_filters_by_keyword(
    name: str,
) -> None:
    """``inspect.signature`` prints the call form of each of the twenty-three tasks,
    the sync facade's and its async twin's alike."""
    for fn in (getattr(tasks, name), getattr(tasks, f"{name}_async")):
        printed = inspect.signature(fn).replace(return_annotation=inspect.Signature.empty)
        assert str(printed) == CALL_FORMS[name], fn.__name__
    assert sorted(CALL_FORMS) == sorted(tasks.__all__)


def test_a_filter_by_position_or_by_its_former_name_is_refused_before_any_request(
    respx_mock: respx.MockRouter,
) -> None:
    """A Python call that passes a filter, or a series' month, by position fails at the call,
    and so does one that names ``partner_code``, ``year`` or ``statistical_year`` where the
    filter took the name of upstream's field; respx is active with no route mounted."""
    with pytest.raises(TypeError):
        tasks.get_census_exports("CH", 2026, 8, "02")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        tasks.get_customs_district_imports("IC", 2026, 8, None, 10)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        tasks.get_census_export_series("IC", 2026, 7, 2026, 8)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        tasks.get_un_exports("IC", 2019, "US")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        tasks.list_countries("R05")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="partner_code"):
        tasks.get_un_exports("IC", 2019, partner_code="US")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="'year'"):
        tasks.get_un_release_dates(ProductType.X, year=2019)  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="statistical_year"):
        tasks.get_census_release_dates(ProductType.X, statistical_year=2026)  # type: ignore[call-arg]
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize("task", DATA_TASKS, ids=[t.__name__ for t in DATA_TASKS])
def test_a_discontinued_leaf_after_its_month_is_the_empty_list_with_a_note_unsent(
    respx_mock: respx.MockRouter, task: Callable[..., Any]
) -> None:
    """``D1`` (Denmark) was discontinued in 198712 and is no other code's parent: every
    Census task answers 2026-08 with the empty list, sending no request, and a note that
    keeps every word of the refusal it replaced, ``9U`` and ``DA``, the codes of the same
    name, among them (https://github.com/xippios/sdk-usda-gats/issues/57, part 7, way P2).
    The answer is the packaged countries list's, so its time is that list's fetch."""
    result = task("D1", 2026, 8)
    assert result.data == []
    assert result.meta.notes == [D1_2026_08]
    assert result.meta.request == {"partner_code": "D1", "year": 2026, "month": 8}
    assert (result.meta.vintage, result.meta.published_at) == (None, None)
    assert result.meta.retrieved_at == COUNTRIES_FETCHED
    assert result.meta.names == {"partner_code": {"D1": "Denmark"}}
    assert respx_mock.calls.call_count == 0


def test_the_countries_tool_says_what_a_census_task_does_after_a_leafs_month() -> None:
    """The text of the ``list_countries`` tool says that a Census task answers a month
    after a leaf's ``discontinued_on`` with the empty list and a note, as the test above
    holds, where it called that month the last a Census task accepts."""
    from xippios.core.mcp.server import _description

    description = " ".join(_description(tasks.list_countries).split())
    assert "the last a Census task accepts" not in description
    assert "a Census task answers a later month with the empty list and a note" in description


REPOSITORY_PATHS = (
    ".github/",
    "changelog/",
    "docs/",
    "scripts/",
    "src/",
    "tests/",
    "CHANGELOG.md",
    "CLAUDE.md",
    "README.md",
)
"""The folders and documents of the repository that the wheel, ``src/xippios`` alone, leaves
out, so that an agent reading a tool has none of them to open."""


def _schema_texts(schema: object) -> Iterator[str]:
    """Every ``description`` of a JSON schema, its properties' and its definitions' among them."""
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key == "description" and isinstance(value, str):
                yield value
            else:
                yield from _schema_texts(value)
    elif isinstance(schema, list):
        for item in schema:
            yield from _schema_texts(item)


@pytest.mark.anyio
async def test_no_tool_text_names_a_path_of_the_repository() -> None:
    """An agent reads a tool's description and the texts of its arguments over MCP, from the
    installed package, so no text of the twenty-three tools names a file of the repository that
    the wheel leaves out (sdk-core conventions §8): ``docs/upstream/OBSERVED.md`` stays the
    maintainers', cited from the module docstring."""
    from mcp.client import Client

    async with Client(server) as client:
        listed = (await client.list_tools()).tools
    assert len(listed) == 23
    named: dict[str, list[str]] = {}
    for tool in listed:
        texts = [tool.description or "", *_schema_texts(tool.input_schema)]
        paths = [path for path in REPOSITORY_PATHS if any(path in text for text in texts)]
        if paths:
            named[tool.name] = paths
    assert named == {}


def test_a_discontinued_leaf_passes_for_a_month_before_its_end(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """``D1`` (Denmark) for 1987-06, before its 198712: the check passes, the recorded
    exports list (from 196701) has the month, and the data request goes out. NOT
    RECORDED: no answer for Denmark in 1987 is recorded, so the data route answers GATS's
    recorded empty answer, ``[]``, and the test asserts of the month only what was sent, with
    the month's release time that the recorded exports list gives (conventions §10,
    kind 3)."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    url = f"{BASE_URL}/api/gats/censusExports/partnerCode/D1/year/1987/month/6"
    data = respx_mock.get(url).mock(return_value=httpx.Response(200, json=[]))
    result = tasks.get_census_exports("D1", 1987, 6)
    assert result.meta.vintage == _release_time(EXPORT_RELEASES, "198706")
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    assert sent_urls(data) == [url]


def _exports_url(code: str) -> str:
    return f"{BASE_URL}/api/gats/censusExports/partnerCode/{code}/year/2026/month/8"


@pytest.mark.parametrize(
    ("code", "count"),
    [("AS", 669), ("A2", 669), ("Y1", 597), ("AC", 253)],
    ids=["parent_AS", "child_A2", "parent_Y1", "child_AC"],
)
def test_a_parent_and_its_child_answer_for_a_current_month(
    replay_fixture: ReplayFixture, code: str, count: int
) -> None:
    """Recorded 2026-10-28 for 2026-08: ``AS`` (Australia, discontinued 198712) and ``Y1``
    (Leeward-Windward Islands, discontinued 198801) are parents and pass the check, as do
    their children ``A2`` (Australia) and ``AC`` (Antigua and Barbuda); GATS answers each
    under its own code, with the month's release as for any partner."""
    case = f"{code}_2026_8"
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, case)
    result = tasks.get_census_exports(code, 2026, 8)
    assert len(result.data) == count
    assert {r.country_code for r in result.data} == {code}
    assert {r.date for r in result.data} == {"202608"}
    assert [r.hs10_code for r in result.data] == [r["hS10Code"] for r in _recorded(EXPORTS, case)]
    assert result.meta.source == "usda-gats"
    assert result.meta.endpoint == "GATSData_GetCensusExports"
    assert result.meta.request == {"partner_code": code, "year": 2026, "month": 8}
    assert result.meta.vintage == RELEASED_2026_08
    _published_naive(result.meta)
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    assert sent_urls(data) == [_exports_url(code)]


def test_a_parent_answers_the_aggregate_of_its_children(replay_fixture: ReplayFixture) -> None:
    """As recorded for 2026-08: ``Y1`` holds every HS10 code of ``AC``, one of its nine
    islands, at no lower a value or quantity, and more in all; ``AS`` answers the records
    of ``A2``, its child of the same name, apart from the code, while ``NF`` (Norfolk
    Island), another child, answers ``[]``."""
    replay_fixture(EXPORT_RELEASES, "all")
    for code in ("Y1", "AC", "AS", "A2", "NF"):
        replay_fixture(EXPORTS, f"{code}_2026_8")
    islands = {r.hs10_code: r for r in tasks.get_census_exports("Y1", 2026, 8).data}
    antigua = tasks.get_census_exports("AC", 2026, 8).data
    assert {r.hs10_code for r in antigua} <= set(islands)
    for record in antigua:
        whole = islands[record.hs10_code]
        assert record.value <= whole.value, record.hs10_code
        assert record.quantity1 <= whole.quantity1, record.hs10_code
    assert sum(r.value for r in antigua) < sum(r.value for r in islands.values())
    australia = tasks.get_census_exports("AS", 2026, 8).data
    child = tasks.get_census_exports("A2", 2026, 8).data
    assert [r.model_dump(exclude={"country_code"}) for r in australia] == [
        r.model_dump(exclude={"country_code"}) for r in child
    ], "the same records apart from the code"
    assert tasks.get_census_exports("NF", 2026, 8).data == []


@pytest.mark.parametrize(
    "code", ["NF", "18", "01"], ids=["child_NF", "numbered_ASEAN", "numbered_Caribbean"]
)
def test_a_child_or_numbered_code_without_exports_is_an_empty_result(
    replay_fixture: ReplayFixture, code: str
) -> None:
    """Recorded for 2026-08: ``NF`` (Norfolk Island, a child of ``AS``), ``18`` (ASEAN)
    and ``01`` (Caribbean,nes), two-digit codes of region ``R99``, answer HTTP 200 with
    ``[]``. The codes are listed and the month is released, so empty means no data, as
    for any listed partner without trade, and nothing is refused."""
    case = f"{code}_2026_8"
    assert load_fixture(FIXTURES / EXPORTS / f"{case}.json").response.status == 200
    assert _recorded(EXPORTS, case) == []
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, case)
    result = tasks.get_census_exports(code, 2026, 8)
    assert result.data == []
    assert result.meta.request == {"partner_code": code, "year": 2026, "month": 8}
    assert result.meta.vintage == RELEASED_2026_08, "the month's release, data or none"
    _published_naive(result.meta)
    assert sent_urls(data) == [_exports_url(code)]


def test_a_discontinued_leaf_answers_as_upstream_does_and_sends_nothing(
    replay_fixture: ReplayFixture,
) -> None:
    """``GC`` (Germany, Democratic Republic, discontinued 199009) is a leaf, a child of
    ``GM`` (Germany); GATS answered 2026-08 with ``[]`` as recorded, and the task answers
    the same empty list before either request, with the note naming the parent."""
    assert _recorded(EXPORTS, "GC_2026_8") == []
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "GC_2026_8")
    result = tasks.get_census_exports("GC", 2026, 8)
    assert result.data == [], "as GATS answered"
    (note,) = result.meta.notes
    assert note.startswith(
        "partner_code 'GC' (Germany, Democratic Republic) was discontinued in 199009"
    )
    assert "so 2026-08 (202608) answers the empty list. Nothing was sent." in note
    assert "Its parent code GM (Germany) is accepted for every month." in note
    assert sent_urls(releases) == []
    assert sent_urls(data) == []


@pytest.mark.anyio
async def test_a_parent_code_over_mcp_end_to_end(replay_fixture: ReplayFixture) -> None:
    """``Y1`` (Leeward-Windward Islands, a parent discontinued 198801) through the MCP tool
    for 2026-08: its 597 rows are cut at the default cap with the filter note, every row
    under ``Y1``."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "Y1_2026_8")
    arguments: dict[str, object] = {"partner_code": "Y1", "year": 2026, "month": 8}
    payload = await mcp_call(server, "usda_gats_get_census_exports", arguments)
    shown = len(payload["data"])
    assert payload["note"] == (
        f"showing {shown} of 597 rows (cap: 200 rows or 65536 bytes); {HS10_NOTE}; "
        f"continue with offset={shown}"
    )
    assert {row["country_code"] for row in payload["data"]} == {"Y1"}
    assert payload["meta"]["endpoint"] == "GATSData_GetCensusExports"
    assert payload["meta"]["request"] == arguments
    assert payload["meta"]["vintage"] == RELEASED_2026_08
    assert payload["meta"]["published_at_naive"] is True
    assert sent_urls(data) == [_exports_url("Y1")]


@pytest.mark.parametrize(
    ("task", "releases", "wrapper", "path", "own_release", "count"),
    [
        (tasks.get_census_imports, IMPORT_RELEASES, IMPORTS, "censusImports", True, 27),
        (tasks.get_census_reexports, EXPORT_RELEASES, RE_EXPORTS, "censusReExports", False, 92),
    ],
    ids=["imports", "re_exports"],
)
def test_a_parent_answers_the_other_census_flows_as_recorded(
    replay_fixture: ReplayFixture,
    task: Callable[..., Any],
    releases: str,
    wrapper: str,
    path: str,
    own_release: bool,
    count: int,
) -> None:
    """``Y1`` (Leeward-Windward Islands, a parent discontinued 198801) through the imports and
    the re-exports of 2026-08: the task answers every recorded record, 27 imports and 92
    re-exports, each under ``Y1``, with the month's release where its flow's list states its
    own."""
    replay_fixture(releases, "all")
    data = replay_fixture(wrapper, "Y1_2026_8")
    result = task("Y1", 2026, 8)
    assert len(result.data) == count
    assert [r.hs10_code for r in result.data] == [
        r["hS10Code"] for r in _recorded(wrapper, "Y1_2026_8")
    ]
    assert {r.country_code for r in result.data} <= {"Y1"}
    assert {r.date for r in result.data} <= {"202608"}
    assert result.meta.request == {"partner_code": "Y1", "year": 2026, "month": 8}
    if own_release:
        assert result.meta.vintage == RELEASED_2026_08
    else:
        _no_vintage(result.meta)
    url = f"{BASE_URL}/api/gats/{path}/partnerCode/Y1/year/2026/month/8"
    assert sent_urls(data) == [url]


def test_a_parent_answers_the_district_imports_as_recorded(replay_fixture: ReplayFixture) -> None:
    """``Y1`` through the customs-district imports of 2026-08: every recorded record, 31, one
    per district and HS10 code, each under ``Y1``."""
    replay_fixture(IMPORT_RELEASES, "all")
    data = replay_fixture(DISTRICT_IMPORTS, "Y1_2026_8")
    result = tasks.get_customs_district_imports("Y1", 2026, 8)
    assert len(result.data) == 31
    assert [(r.customs_district_id, r.hs10_code) for r in result.data] == [
        (r["customsDistrictId"], r["hS10Code"]) for r in _recorded(DISTRICT_IMPORTS, "Y1_2026_8")
    ]
    assert {r.country_code for r in result.data} <= {"Y1"}
    _no_vintage(result.meta)
    url = f"{BASE_URL}/api/gats/customsDistrictImports/partnerCode/Y1/year/2026/month/8"
    assert sent_urls(data) == [url]


def test_a_parents_district_imports_add_up_to_its_census_imports() -> None:
    """Where both recordings of ``Y1`` are whole, each HS10 code's district records add up to
    its record in the Census imports: the value, both quantities and the five import fields,
    as for Iceland's district records of every flow."""
    whole = [
        load_fixture(FIXTURES / wrapper / "Y1_2026_8.json").response
        for wrapper in (DISTRICT_IMPORTS, IMPORTS)
    ]
    assert not any(response.truncated for response in whole), "both whole"
    fields = (
        "value",
        "quantity1",
        "quantity2",
        "consumptionValue",
        "consumptionQuantity1",
        "consumptionQuantity2",
        "consumptionCIFValue",
        "cifValue",
    )
    added: dict[str, dict[str, Decimal]] = {}
    for record in _recorded(DISTRICT_IMPORTS, "Y1_2026_8"):
        sums = added.setdefault(str(record["hS10Code"]), dict.fromkeys(fields, Decimal(0)))
        for field in fields:
            sums[field] += Decimal(str(record[field]))
    census = {str(r["hS10Code"]): r for r in _recorded(IMPORTS, "Y1_2026_8")}
    assert set(added) == set(census)
    for code, sums in added.items():
        assert {f: sums[f] for f in fields} == {f: Decimal(str(census[code][f])) for f in fields}, (
            code
        )


@pytest.mark.parametrize(
    "code",
    ["CK", "KT", "05", "13", "16"],
    ids=["child_CK", "child_KT", "numbered_05", "numbered_13", "numbered_16"],
)
def test_a_child_of_australia_or_a_numbered_code_answers_the_exports_as_recorded(
    replay_fixture: ReplayFixture, code: str
) -> None:
    """``CK`` (Cocos (Keeling) Islands) and ``KT`` (Christmas Island), children of ``AS``,
    and ``05``, ``13`` and ``16``, codes of region ``R99``, through the exports of 2026-08:
    each answered ``[]`` as recorded, and the task answers the empty list, refusing nothing."""
    case = f"{code}_2026_8"
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, case)
    result = tasks.get_census_exports(code, 2026, 8)
    assert _recorded(EXPORTS, case) == []
    assert result.data == []
    assert [r.hs10_code for r in result.data] == [r["hS10Code"] for r in _recorded(EXPORTS, case)]
    assert {r.country_code for r in result.data} <= {code}
    assert result.meta.request == {"partner_code": code, "year": 2026, "month": 8}
    assert result.meta.vintage == RELEASED_2026_08, "the month's release, data or none"
    assert sent_urls(data) == [_exports_url(code)]


def test_an_iso_code_leads_to_the_partner_code_before_any_request(
    respx_mock: respx.MockRouter,
) -> None:
    """``CHN`` is China's ISO and GENC code and no code of GATS's own, whatever GATS's list holds
    by now: the refusal says so and names ``CH`` alone, by core's ``hints``, and reads no list
    (sdk-core ADR-0045, decision 3; ADR-0074). Such a refusal names no closest codes."""
    with pytest.raises(UnknownCode) as info:
        tasks.get_census_exports("CHN", 2026, 8)
    assert info.value.closest == ()
    assert str(info.value) == (
        "'CHN' is not a partner_code in the packaged countries list (fetched 2026-10-28). Nothing "
        "was sent. It is an ISO or GENC code, and GATS's country codes are its own. Did you mean "
        "CH (China)? GATS answers an unknown partner code with an empty result, the same as a "
        "partner without trade, so the package refuses it."
    )
    with pytest.raises(UnknownCode, match=r"Did you mean IC \(Iceland\)"):
        tasks.get_customs_district_imports("ISL", 2026, 8)
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize("task", DISTRICT_TASKS, ids=[t.__name__ for t in DISTRICT_TASKS])
def test_a_customs_district_that_is_no_integer_is_refused_before_any_request(
    respx_mock: respx.MockRouter, task: Callable[..., Any]
) -> None:
    with pytest.raises(InvalidRequestError, match="customs_district_id must be an integer"):
        task("IC", 2026, 8, customs_district_id=True)
    assert respx_mock.calls.call_count == 0


OTHER_FLOWS_LIST: list[Callable[..., Any]] = [
    tasks.get_census_reexports,
    tasks.get_census_reexport_series,
    tasks.get_customs_district_exports,
    tasks.get_customs_district_imports,
    tasks.get_customs_district_reexports,
    tasks.get_customs_district_export_series,
    tasks.get_customs_district_import_series,
    tasks.get_customs_district_reexport_series,
    tasks.get_un_reexports,
]
"""The nine tasks whose release list is another flow's: the Census and UN Trade re-exports,
which have none of their own, and the customs-district tasks and series, whose records the
Census lists do not name."""


@pytest.mark.parametrize("task", OTHER_FLOWS_LIST, ids=[t.__name__ for t in OTHER_FLOWS_LIST])
def test_a_task_that_reads_another_flows_list_says_why_its_vintage_is_empty(
    task: Callable[..., Any],
) -> None:
    """Each of the nine says in its description, the tool's text, that ``meta.vintage`` and
    ``meta.published_at`` stay empty and that the list it reads states another release
    (sdk-core ADR-0060, decisions 2 and 8)."""
    from xippios.core.mcp.server import _description

    description = " ".join(_description(task).split())
    assert "``meta.vintage`` and ``meta.published_at`` stay empty" in description
    assert "assum" in description, "the refusal's assumption that the list holds"


def test_get_census_reexports(replay_fixture: ReplayFixture) -> None:
    """Iceland in August 2026: 12 records. Only the exports release list is mounted: the
    re-exports have none of their own, and a request for the imports list would fail. The
    exports list states the exports' release, not the re-exports', so ``vintage`` stays
    empty."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(RE_EXPORTS, "IC_2026_8")
    result = tasks.get_census_reexports("IC", 2026, 8)
    assert len(result.data) == 12
    first = result.data[0]
    assert (first.hs10_code, first.value, first.census_uom_id1) == (
        "0709202000",
        Decimal("5439.0"),
        47,
    )
    assert [r.hs10_code for r in result.data] == [
        r["hS10Code"] for r in _recorded(RE_EXPORTS, "IC_2026_8")
    ], "every record, in upstream order"
    assert {(r.country_code, r.date) for r in result.data} == {("IC", "202608")}
    assert result.meta.endpoint == "GATSData_GetCensusReExports"
    assert result.meta.request == {
        "partner_code": "IC",
        "year": 2026,
        "month": 8,
    }
    _no_vintage(result.meta)
    chapter = tasks.get_census_reexports("IC", 2026, 8, hs10_code="62")
    assert [r.hs10_code for r in chapter.data] == [
        "6201409000",
        "6203493000",
        "6208911000",
        "6210401000",
    ]
    assert chapter.meta.request["hs10_code"] == "62"
    assert sent_urls(releases) == [EXPORT_RELEASES_URL], "the list once, from the cache after"
    assert sent_urls(data) == [IC_RE_EXPORTS_URL], "the filter is the cache's answer"


def test_a_re_export_month_not_released_says_which_list_was_checked(
    replay_fixture: ReplayFixture,
) -> None:
    replay_fixture(EXPORT_RELEASES, "all")
    with pytest.raises(NotFoundError) as info:
        tasks.get_census_reexports("IC", 2035, 1)
    message = info.value.message
    assert message.startswith("GATS has no Census re-exports for 203501: it is not released yet")
    assert "the latest exports month released is 202608" in message
    assert (
        "GATS publishes no release list for re-exports: the package read the exports list "
        "and assumes that it holds for re-exports."
    ) in message, "the list read and the assumption"


@pytest.mark.parametrize(
    ("task", "endpoint", "fixture", "release_list", "release_url", "url", "count", "in_ny"),
    [
        (
            tasks.get_customs_district_exports,
            "GATSData_GetCustomsDistrictsExports",
            DISTRICT_EXPORTS,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            IC_DISTRICT_EXPORTS_URL,
            107,
            16,
        ),
        (
            tasks.get_customs_district_imports,
            "GATSData_GetCustomsDistrictsImports",
            DISTRICT_IMPORTS,
            IMPORT_RELEASES,
            IMPORT_RELEASES_URL,
            IC_DISTRICT_IMPORTS_URL,
            123,
            28,
        ),
        (
            tasks.get_customs_district_reexports,
            "GATSData_GetCustomsDistrictsReExports",
            DISTRICT_RE_EXPORTS,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            IC_DISTRICT_RE_EXPORTS_URL,
            13,
            5,
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
def test_customs_district_tasks(
    replay_fixture: ReplayFixture,
    task: Callable[..., Any],
    endpoint: str,
    fixture: str,
    release_list: str,
    release_url: str,
    url: str,
    count: int,
    in_ny: int,
) -> None:
    """Iceland in August 2026, by customs district. Only the right release list is
    mounted: the imports list for imports, the exports list for exports and, by
    assumption, re-exports; a request for the other would fail. The list states the
    Census flow's release, not the districts' records', so ``vintage`` stays empty.
    ``customs_district_id`` keeps one district after the one data request."""
    releases = replay_fixture(release_list, "all")
    data = replay_fixture(fixture, "IC_2026_8")
    result = task("IC", 2026, 8)
    assert len(result.data) == count
    assert [(r.customs_district_id, r.hs10_code) for r in result.data] == [
        (r["customsDistrictId"], r["hS10Code"]) for r in _recorded(fixture, "IC_2026_8")
    ], "every record, in upstream order"
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {
        "partner_code": "IC",
        "year": 2026,
        "month": 8,
    }
    _no_vintage(result.meta)
    new_york = task("IC", 2026, 8, customs_district_id=10)
    assert len(new_york.data) == in_ny
    assert {r.customs_district_id for r in new_york.data} == {10}
    assert new_york.data == [r for r in result.data if r.customs_district_id == 10]
    assert new_york.meta.request["customs_district_id"] == 10
    assert sent_urls(releases) == [release_url]
    assert sent_urls(data) == [url], "the filter is not sent upstream, the month cached"


def test_both_filters_narrow_the_district_imports(replay_fixture: ReplayFixture) -> None:
    """Fish fillets (``0304``) from Iceland: 51 records over every district, 13 through
    New York (district 10)."""
    replay_fixture(IMPORT_RELEASES, "all")
    replay_fixture(DISTRICT_IMPORTS, "IC_2026_8")
    fillets = tasks.get_customs_district_imports("IC", 2026, 8, hs10_code="0304")
    assert len(fillets.data) == 51
    both = tasks.get_customs_district_imports(
        "IC", 2026, 8, hs10_code="0304", customs_district_id=10
    )
    assert len(both.data) == 13
    assert all(r.customs_district_id == 10 and r.hs10_code.startswith("0304") for r in both.data)
    assert both.meta.request == {
        "partner_code": "IC",
        "year": 2026,
        "month": 8,
        "hs10_code": "0304",
        "customs_district_id": 10,
    }
    assert isinstance(both.data[0].consumption_cif_value, Decimal)
    empty = tasks.get_customs_district_imports("IC", 2026, 8, customs_district_id=99)
    assert empty.data == [], "a listed district without imports from Iceland"
    _no_vintage(empty.meta)


def test_a_district_month_not_released_is_not_found(replay_fixture: ReplayFixture) -> None:
    replay_fixture(IMPORT_RELEASES, "all")
    with pytest.raises(
        NotFoundError, match="GATS has no Census customs-district imports for 203501"
    ) as info:
        tasks.get_customs_district_imports("IC", 2035, 1)
    assert (
        "GATS publishes no release list for customs-district imports: the package read the "
        "imports list and assumes that it holds for customs-district imports."
    ) in info.value.message


@pytest.mark.anyio
async def test_the_district_tools_name_both_filters_when_cut(
    replay_fixture: ReplayFixture,
) -> None:
    """Exports to China by district, 1,697 rows, over MCP: cut at the default cap with a
    note naming ``hs10_code`` and ``customs_district_id`` and no ``offset``, since the
    district tools stay unpaged (sdk-core ADR-0061, decision 9); one district of Iceland's
    exports comes back whole."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(DISTRICT_EXPORTS, "CH_2026_8")
    payload = await mcp_call(
        server,
        "usda_gats_get_customs_district_exports",
        {"partner_code": "CH", "year": 2026, "month": 8},
    )
    shown = len(payload["data"])
    assert shown == 200
    assert payload["note"] == (
        f"showing {shown} of 1697 rows (cap: 200 rows or 65536 bytes); {DISTRICT_NOTE}"
    )
    assert "offset" not in payload["note"], "a district answer has no bound: no paged cap"
    assert (payload["meta"]["vintage"], payload["meta"]["published_at"]) == (None, None)
    assert "customs_district_id" not in payload["meta"]["request"], "not given, left out"


@pytest.mark.anyio
async def test_the_district_and_re_export_tools_end_to_end(
    replay_fixture: ReplayFixture,
) -> None:
    replay_fixture(EXPORT_RELEASES, "all")
    district = replay_fixture(DISTRICT_RE_EXPORTS, "IC_2026_8")
    re_exports = replay_fixture(RE_EXPORTS, "IC_2026_8")
    arguments: dict[str, object] = {"partner_code": "IC", "year": 2026, "month": 8}
    new_york = await mcp_call(
        server,
        "usda_gats_get_customs_district_reexports",
        {**arguments, "customs_district_id": 10},
    )
    assert len(new_york["data"]) == 5
    assert "note" not in new_york
    assert new_york["data"][0] == {
        "customs_district_id": 10,
        "date": "202608",
        "country_code": "IC",
        "hs10_code": "0709202000",
        "census_uom_id1": 47,
        "census_uom_id2": 47,
        "fas_converted_uom_id": 70,
        "fas_non_converted_uom_id": 70,
        "quantity1": 700.0,
        "quantity2": 0.0,
        "value": 5439.0,
    }, "Decimal values are JSON numbers (sdk-core ADR-0031)"
    whole = await mcp_call(server, "usda_gats_get_census_reexports", arguments)
    assert len(whole["data"]) == 12
    assert whole["meta"]["endpoint"] == "GATSData_GetCensusReExports"
    assert (whole["meta"]["vintage"], new_york["meta"]["vintage"]) == (None, None)
    assert sent_urls(district) == [IC_DISTRICT_RE_EXPORTS_URL]
    assert sent_urls(re_exports) == [IC_RE_EXPORTS_URL]
    districts = replay_fixture(DISTRICT_LIST, "all")
    with pytest.raises(AssertionError, match="error: UnknownCode: 12 is not a customs_district_id"):
        await mcp_call(
            server,
            "usda_gats_get_customs_district_reexports",
            {**arguments, "customs_district_id": 12},
        )
    assert sent_urls(districts) == [DISTRICT_LIST_URL], "looked up at GATS before the refusal"
    ended = await mcp_call(
        server, "usda_gats_get_census_reexports", {**arguments, "partner_code": "GC"}
    )
    assert ended["data"] == []
    assert ended["meta"]["notes"][0].startswith("partner_code 'GC' (Germany, Democratic")
    assert sent_urls(re_exports) == [IC_RE_EXPORTS_URL], "the leaf's month sent nothing"


@pytest.mark.parametrize(
    ("product_type", "endpoint", "fixture", "url"),
    [
        (
            ProductType.X,
            "GATSData_GetCensusExportDataReleaseInfo",
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
        ),
        (
            ProductType.M,
            "GATSData_GetCensusImportDataReleaseInfo",
            IMPORT_RELEASES,
            IMPORT_RELEASES_URL,
        ),
    ],
    ids=["X", "M"],
)
def test_get_census_release_dates(
    replay_fixture: ReplayFixture,
    product_type: ProductType,
    endpoint: str,
    fixture: str,
    url: str,
) -> None:
    route = replay_fixture(fixture, "all")
    before = datetime.now(UTC)
    result = tasks.get_census_release_dates(product_type)
    after = datetime.now(UTC)
    assert len(result.data) == 716
    assert result.data[0].statistical_year_month == "202608"
    assert result.data[-1].statistical_year_month == "196701"
    assert {r.product_type for r in result.data} == {product_type}
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {"product_type": product_type.value}
    # The newest release of the list as upstream wrote it (conventions §4).
    assert result.meta.vintage == RELEASED_2026_08 == _release_time(fixture, "202608")
    assert result.meta.vintage == max(r.release_time_stamp for r in result.data).isoformat()
    _published_naive(result.meta)
    # Fetched now, from the wire: the time the answer arrived, not the recording's.
    assert_time_between(result.meta.retrieved_at, before, after)
    assert sent_urls(route) == [url]


def test_a_plain_code_is_a_product_type(replay_fixture: ReplayFixture) -> None:
    replay_fixture(IMPORT_RELEASES, "all")
    result = tasks.get_census_release_dates("M")  # type: ignore[arg-type]
    assert result.meta.endpoint == "GATSData_GetCensusImportDataReleaseInfo"
    assert result.meta.request == {"product_type": "M"}


@pytest.mark.parametrize(
    ("statistical_year_month", "months"),
    [
        ("2026", [f"2026{month:02d}" for month in range(8, 0, -1)]),
        ("2025", [f"2025{month:02d}" for month in range(12, 0, -1)]),
        ("1987", [f"1987{month:02d}" for month in range(12, 0, -1)]),
        ("1967", [f"1967{month:02d}" for month in range(12, 0, -1)]),
        ("202608", ["202608"]),
        ("198706", ["198706"]),
        ("1966", []),
        ("2027", []),
        ("202609", []),
    ],
    ids=[
        "2026_eight_months",
        "2025",
        "1987",
        "1967_the_first",
        "one_month",
        "one_month_of_1987",
        "1966_before",
        "2027_after",
        "202609_not_released",
    ],
)
def test_statistical_year_month_keeps_the_months_it_starts_after_the_one_request(
    replay_fixture: ReplayFixture, statistical_year_month: str, months: list[str]
) -> None:
    """The recorded exports list, 716 months: ``statistical_year_month``, named after the
    field it reads, keeps the records whose ``statisticalYearMonth`` starts with it, a year
    or one month, newest first as upstream sends them, record for record the whole list's;
    a prefix no record starts with gives an empty list, not an error. The filter is not sent
    upstream and is recorded in ``meta.request`` (sdk-core ADR-0061, decision 2), and the
    vintage stays the whole list's newest release, an empty answer's too (conventions §4)."""
    route = replay_fixture(EXPORT_RELEASES, "all")
    whole = tasks.get_census_release_dates(ProductType.X).data
    result = tasks.get_census_release_dates(
        ProductType.X, statistical_year_month=statistical_year_month
    )
    assert [r.statistical_year_month for r in result.data] == months
    assert result.data == [r for r in whole if r.statistical_year_month in months]
    assert result.meta.request == {
        "product_type": "X",
        "statistical_year_month": statistical_year_month,
    }
    assert result.meta.vintage == RELEASED_2026_08
    _published_naive(result.meta)
    entry = cache.get(cache_key("GET", httpx.URL(EXPORT_RELEASES_URL)))
    assert entry is not None
    assert result.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)
    assert sent_urls(route) == [EXPORT_RELEASES_URL], "one request, the filter not sent"


def test_the_release_times_of_a_statistical_year(replay_fixture: ReplayFixture) -> None:
    """2025's twelve months carry the annual revision's time, 1987's the time of the
    release that last revised them, as upstream states it."""
    replay_fixture(IMPORT_RELEASES, "all")
    revised = tasks.get_census_release_dates(ProductType.M, statistical_year_month="2025").data
    assert {r.release_time_stamp.isoformat() for r in revised} == {"2026-06-24T08:00:00"}
    old = tasks.get_census_release_dates(ProductType.M, statistical_year_month="1987").data
    assert {r.release_time_stamp.isoformat() for r in old} == {"2008-01-01T08:00:00"}


@pytest.mark.parametrize(
    "statistical_year_month",
    [2026, 202608, "26", "20260", "2026-08", "202600", "202613", "0999", True, " 2026"],
)
def test_a_statistical_year_month_that_is_no_year_or_month_is_refused_before_the_request(
    respx_mock: respx.MockRouter, statistical_year_month: object
) -> None:
    """A prefix of the field's six digits is one year, four digits as text, or one month,
    six: an integer, a part of a year, a separator or a month outside 01 to 12 is refused
    before the request."""
    with pytest.raises(InvalidRequestError) as info:
        tasks.get_census_release_dates(
            ProductType.X,
            statistical_year_month=statistical_year_month,  # type: ignore[arg-type]
        )
    assert info.value.message == (
        'statistical_year_month must be a year as four digits, such as "2026", or a month as '
        f'six, such as "202608", as text, got {statistical_year_month!r}. Nothing was sent.'
    )
    assert respx_mock.calls.call_count == 0


@pytest.mark.anyio
async def test_the_release_dates_tool_with_statistical_year_month_end_to_end(
    replay_fixture: ReplayFixture,
) -> None:
    """Over MCP one year's months come back whole, without a note, the filter in
    ``meta.request``; a year the list lacks is an empty result, not an error."""
    route = replay_fixture(IMPORT_RELEASES, "all")
    tool = "usda_gats_get_census_release_dates"
    payload = await mcp_call(server, tool, {"product_type": "M", "statistical_year_month": "2026"})
    assert [row["statistical_year_month"] for row in payload["data"]] == [
        f"2026{month:02d}" for month in range(8, 0, -1)
    ]
    assert payload["data"][0]["release_time_stamp"] == RELEASED_2026_08
    assert "note" not in payload
    assert payload["meta"]["endpoint"] == "GATSData_GetCensusImportDataReleaseInfo"
    assert payload["meta"]["request"] == {"product_type": "M", "statistical_year_month": "2026"}
    before = await mcp_call(server, tool, {"product_type": "M", "statistical_year_month": "1966"})
    assert before["data"] == []
    assert before["meta"]["request"] == {"product_type": "M", "statistical_year_month": "1966"}
    month = await mcp_call(server, tool, {"product_type": "M", "statistical_year_month": "202608"})
    assert [row["statistical_year_month"] for row in month["data"]] == ["202608"]
    assert sent_urls(route) == [IMPORT_RELEASES_URL], "the later calls from the cache"


SINCE_REFUSED = (
    "since must be the meta.vintage text of an earlier call, an ISO date and time without a "
    "time zone such as '2026-10-06T08:00:00'; got {since!r}, and {reason}. Nothing was sent."
)
"""The refusal of a ``since`` that the package's reader cannot read, before the request."""


@pytest.mark.parametrize(
    ("since", "months"),
    [
        ("2026-09-03T08:00:00", ["202608"]),
        (RELEASED_2026_08, []),
        ("2026-06-24T08:00:00", ["202608", "202607", "202606", "202605"]),
        ("2026-10-06", ["202608"]),
    ],
    ids=["after_202607", "the_newest_keeps_none", "the_revision_is_no_newer", "a_day_alone"],
)
@pytest.mark.parametrize(
    ("product_type", "fixture", "url"),
    [
        (ProductType.X, EXPORT_RELEASES, EXPORT_RELEASES_URL),
        (ProductType.M, IMPORT_RELEASES, IMPORT_RELEASES_URL),
    ],
    ids=["X", "M"],
)
def test_since_keeps_the_months_released_strictly_after_it(
    replay_fixture: ReplayFixture,
    product_type: ProductType,
    fixture: str,
    url: str,
    since: str,
    months: list[str],
) -> None:
    """``since``, the ``meta.vintage`` of an earlier call, keeps the months whose release
    time is strictly later, in upstream's order, by core's ``newer_than``: the vintage itself
    keeps none, the annual revision's ``2026-06-24T08:00:00`` keeps the four months released
    after it and none of the 36 it revised at that time, and a day alone is its midnight. The
    vintage stays the whole list's newest release, the marker to store for the next call
    (conventions §4; sdk-core ADR-0052; https://github.com/xippios/sdk-usda-gats/issues/43)."""
    route = replay_fixture(fixture, "all")
    result = tasks.get_census_release_dates(product_type, since=since)
    assert [r.statistical_year_month for r in result.data] == months
    assert all(r.release_time_stamp > datetime.fromisoformat(since) for r in result.data)
    assert result.meta.vintage == RELEASED_2026_08
    _published_naive(result.meta)
    assert result.meta.request == {"product_type": product_type.value, "since": since}
    assert sent_urls(route) == [url], "one request, the filter not sent"


def test_since_and_statistical_year_month_together(replay_fixture: ReplayFixture) -> None:
    """Both filters apply after the one request: 2025's twelve months, re-released at
    ``2026-06-24T08:00:00``, are all newer than ``2026-06-01T00:00:00`` and none newer than
    the revision's own time; the vintage is the whole list's newest, August 2026's, which
    neither answer holds."""
    route = replay_fixture(IMPORT_RELEASES, "all")
    revised = tasks.get_census_release_dates(
        ProductType.M, statistical_year_month="2025", since="2026-06-01T00:00:00"
    )
    assert [r.statistical_year_month for r in revised.data] == [
        f"2025{month:02d}" for month in range(12, 0, -1)
    ]
    assert revised.meta.vintage == RELEASED_2026_08
    assert revised.meta.request == {
        "product_type": "M",
        "statistical_year_month": "2025",
        "since": "2026-06-01T00:00:00",
    }
    unchanged = tasks.get_census_release_dates(
        ProductType.M, statistical_year_month="2025", since="2026-06-24T08:00:00"
    )
    assert unchanged.data == []
    assert unchanged.meta.vintage == RELEASED_2026_08
    _published_naive(unchanged.meta)
    assert sent_urls(route) == [IMPORT_RELEASES_URL]


SINCE_REFUSALS = [
    ("2026-10-06T08:00:00Z", "it carries a time zone, and GATS's release times carry none"),
    ("2026-10-06T08:00:00+00:00", "it carries a time zone, and GATS's release times carry none"),
    ("2026-10-06T08:00:00-05:00", "it carries a time zone, and GATS's release times carry none"),
    ("yesterday", "it is not an ISO date and time"),
    ("", "it is not an ISO date and time"),
    ("202608", "it is not an ISO date and time"),
    ("2026-13-01T00:00:00", "it is not an ISO date and time"),
    (" 2026-10-06T08:00:00", "it is not an ISO date and time"),
    (20261006, "it is not text"),
    (datetime(2026, 10, 6, 8), "it is not text"),
]
"""``since`` values the reader refuses, with the reason the refusal gives: each is an input
of the test, not an answer from GATS."""


@pytest.mark.parametrize(
    ("since", "reason"), SINCE_REFUSALS, ids=[str(since) for since, _ in SINCE_REFUSALS]
)
def test_a_since_with_a_zone_or_unreadable_is_refused_before_the_request(
    respx_mock: respx.MockRouter, since: object, reason: str
) -> None:
    """GATS prints its release times without a zone, so a ``since`` with one cannot be
    compared without inventing one and is refused, never converted, as is a text that is no
    ISO date and time or a value that is no text; the task refuses it before its request,
    for either list, with ``InvalidRequestError`` (conventions §4 and §5; sdk-core ADR-0052,
    decision 5); respx is active with no route mounted."""
    expected = SINCE_REFUSED.format(since=since, reason=reason)
    calls: list[Callable[[], Any]] = [
        lambda: tasks.get_census_release_dates(ProductType.X, since=since),  # type: ignore[arg-type]
        lambda: tasks.get_census_release_dates(ProductType.M, since=since),  # type: ignore[arg-type]
    ]
    for call in calls:
        with pytest.raises(InvalidRequestError) as info:
            call()
        assert info.value.message == expected
    assert respx_mock.calls.call_count == 0


def test_a_filter_refused_before_since_is_named_first(respx_mock: respx.MockRouter) -> None:
    """One refusal names the first problem, the filters in the order of the call form: a
    ``statistical_year_month`` refused before an unreadable ``since`` (sdk-core ADR-0061,
    decision 7)."""
    with pytest.raises(InvalidRequestError, match=r"^statistical_year_month must be"):
        tasks.get_census_release_dates(ProductType.X, statistical_year_month="26", since="x")
    assert respx_mock.calls.call_count == 0


@pytest.mark.anyio
async def test_the_release_dates_tool_takes_since_end_to_end(
    replay_fixture: ReplayFixture,
) -> None:
    """Over MCP ``since`` keeps August 2026 alone, without a note, the vintage the list's
    newest; a ``since`` with a zone is the tool's error, nothing sent."""
    route = replay_fixture(EXPORT_RELEASES, "all")
    tool = "usda_gats_get_census_release_dates"
    payload = await mcp_call(server, tool, {"product_type": "X", "since": "2026-09-03T08:00:00"})
    assert [row["statistical_year_month"] for row in payload["data"]] == ["202608"]
    assert "note" not in payload
    assert payload["meta"]["vintage"] == RELEASED_2026_08
    assert payload["meta"]["published_at_naive"] is True
    assert payload["meta"]["request"] == {"product_type": "X", "since": "2026-09-03T08:00:00"}
    with pytest.raises(AssertionError, match="error: InvalidRequestError: since must be"):
        await mcp_call(server, tool, {"product_type": "X", "since": "2026-09-03T08:00:00Z"})
    assert sent_urls(route) == [EXPORT_RELEASES_URL]


@pytest.mark.anyio
async def test_mcp_tool_call_end_to_end_names_the_filter_when_cut(
    replay_fixture: ReplayFixture,
) -> None:
    """Exports to China in August 2026, 777 rows, over MCP: cut at the default cap with a
    note that names ``hs10_code``, the one filter the tool has (sdk-core ADR-0038), and the
    ``offset`` to continue with; the chapter filter returns all 26 rows of chapter 02,
    without a note, from the client's cache, which keeps the month (sdk-core ADR-0061,
    decision 11)."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    arguments: dict[str, object] = {"partner_code": "CH", "year": 2026, "month": 8}
    payload = await mcp_call(server, "usda_gats_get_census_exports", arguments)
    shown = len(payload["data"])
    assert shown == 200
    assert payload["note"] == (
        f"showing {shown} of 777 rows (cap: 200 rows or 65536 bytes); {HS10_NOTE}; "
        f"continue with offset={shown}"
    )
    assert payload["data"][0] == {
        "date": "202608",
        "country_code": "CH",
        "hs10_code": "0103910000",
        "census_uom_id1": 78,
        "census_uom_id2": 78,
        "fas_converted_uom_id": 78,
        "fas_non_converted_uom_id": 78,
        "quantity1": 394.0,
        "quantity2": 0.0,
        "value": 20672.0,
    }, "Decimal values are JSON numbers (sdk-core ADR-0031)"
    assert payload["meta"]["endpoint"] == "GATSData_GetCensusExports"
    assert payload["meta"]["vintage"] == RELEASED_2026_08
    assert payload["meta"]["published_at"] == payload["meta"]["vintage"]
    assert payload["meta"]["published_at_naive"] is True
    chapter = await mcp_call(
        server, "usda_gats_get_census_exports", {**arguments, "hs10_code": "02"}
    )
    assert len(chapter["data"]) == 26
    assert "note" not in chapter
    assert sent_urls(data) == [CH_EXPORTS_URL], "the narrower filter is the cache's answer"
    countries = replay_fixture(COUNTRY_LIST, "all")
    with pytest.raises(AssertionError, match="error: UnknownCode: 'ZZ' is not a partner_code"):
        await mcp_call(server, "usda_gats_get_census_exports", {**arguments, "partner_code": "ZZ"})
    assert sent_urls(countries) == [COUNTRY_LIST_URL], "looked up at GATS before the refusal"


@pytest.mark.anyio
async def test_a_cut_month_is_read_whole_by_its_offset(replay_fixture: ReplayFixture) -> None:
    """The three Census month tools take a paged cap, since the client's cache keeps the
    month and the release list (sdk-core ADR-0047, ADR-0061, decision 9): all 777 recorded
    rows of exports to China in August 2026 arrive in upstream order through ``offset``,
    each continuation sending no request (https://github.com/xippios/sdk-usda-gats/issues/32)."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    arguments: dict[str, object] = {"partner_code": "CH", "year": 2026, "month": 8}
    rows: list[dict[str, object]] = []
    while True:
        payload = await mcp_call(
            server, "usda_gats_get_census_exports", {**arguments, "offset": len(rows)}
        )
        rows.extend(payload["data"])
        if not payload["note"].endswith(f"; continue with offset={len(rows)}"):
            break
    assert payload["note"].startswith(f"showing rows {len(rows) - len(payload['data']) + 1} to "), (
        "the last page names its rows and no offset"
    )
    assert [row["hs10_code"] for row in rows] == [
        record["hS10Code"] for record in _recorded(EXPORTS, "CH_2026_8")
    ]
    assert len(rows) == 777
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    assert sent_urls(data) == [CH_EXPORTS_URL], "every continuation is the cache's"


def test_a_narrower_filter_on_a_month_already_read_sends_no_request(
    replay_fixture: ReplayFixture,
) -> None:
    """Every answer enters the client's cache (sdk-core ADR-0061, decision 11): the month
    read whole, the chapter filter answers from the cache, its time the stored one."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(EXPORTS, "CH_2026_8")
    whole = tasks.get_census_exports("CH", 2026, 8)
    chapter = tasks.get_census_exports("CH", 2026, 8, hs10_code="02")
    assert len(whole.data) == 777
    assert len(chapter.data) == 26
    assert sent_urls(data) == [CH_EXPORTS_URL]
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    entry = cache.get(cache_key("GET", httpx.URL(CH_EXPORTS_URL)))
    assert entry is not None
    assert chapter.meta.retrieved_at <= datetime.fromtimestamp(entry.stored_at, UTC)


@pytest.mark.parametrize(
    "tool", ["get_census_exports", "get_census_imports", "get_census_reexports"]
)
def test_the_three_census_month_tools_are_paged(tool: str) -> None:
    """A partner-month is one record per HS10 code, which the HS10 list bounds under the
    cache's bytes, so a second run is the cache's and the tool is paged (sdk-core ADR-0061,
    decision 9)."""
    assert tasks.MCP_CAPS[tool].paged is True


@pytest.mark.parametrize(
    "tool",
    [
        "get_customs_district_exports",
        "get_customs_district_imports",
        "get_customs_district_reexports",
        "get_census_export_series",
        "get_census_import_series",
        "get_census_reexport_series",
        "get_customs_district_export_series",
        "get_customs_district_import_series",
        "get_customs_district_reexport_series",
    ],
)
def test_the_district_tools_and_the_series_stay_unpaged(tool: str) -> None:
    """A district month is one record per code and district, which no list bounds under
    the cache's bytes, and a series' months together can pass them, so a second run could
    send its requests again: these tools stay unpaged (sdk-core ADR-0061, decision 9: a
    tool whose answer can pass the bound stays unpaged)."""
    assert tasks.MCP_CAPS[tool].paged is False


@pytest.mark.anyio
async def test_the_imports_tool_names_the_filter_too(replay_fixture: ReplayFixture) -> None:
    replay_fixture(IMPORT_RELEASES, "all")
    replay_fixture(IMPORTS, "CH_2026_8")
    payload = await mcp_call(
        server, "usda_gats_get_census_imports", {"partner_code": "CH", "year": 2026, "month": 8}
    )
    assert len(payload["data"]) == 179, (
        "the 64 KB cap cuts these wider rows before 200, the names in meta counted"
    )
    assert payload["note"] == (
        f"showing 179 of 3294 rows (cap: 200 rows or 65536 bytes); {HS10_NOTE}; "
        "continue with offset=179"
    )


@pytest.mark.anyio
async def test_the_release_dates_tool_says_its_rows_are_the_newest_months(
    replay_fixture: ReplayFixture,
) -> None:
    """The exports release list, 716 months, over MCP: cut at the default 200 rows, with a
    note of its own that says the rows shown are the newest months and names the tool's
    two filters, ``statistical_year_month`` and ``since``, and a paged cap: the client's cache
    keeps the list for an hour, so ``offset`` answers the next months without a request
    (sdk-core ADR-0047, ADR-0061, decision 9)."""
    route = replay_fixture(EXPORT_RELEASES, "all")
    payload = await mcp_call(server, "usda_gats_get_census_release_dates", {"product_type": "X"})
    assert len(payload["data"]) == 200
    assert payload["data"][0] == {
        "statistical_year_month": "202608",
        "product_type": "X",
        "reporter_code": "US",
        "release_time_stamp": RELEASED_2026_08,
    }
    assert payload["data"][-1]["statistical_year_month"] == "201001", "16 years and 8 months"
    assert payload["note"] == (
        f"showing 200 of 716 rows (cap: 200 rows or 65536 bytes); {RELEASE_DATES_NOTE}; "
        "continue with offset=200"
    )
    assert "statistical_year_month" in payload["note"], (
        "the note names the tool's two filters, statistical_year_month and since"
    )
    after = await mcp_call(
        server, "usda_gats_get_census_release_dates", {"product_type": "X", "offset": 200}
    )
    assert after["data"][0]["statistical_year_month"] == "200912"
    assert after["note"].startswith("showing rows 201 to 400 of 716")
    assert sent_urls(route) == [EXPORT_RELEASES_URL], "the continuation is the cache's"


def test_values_are_json_numbers_over_http(replay_fixture: ReplayFixture) -> None:
    """sdk-core ADR-0031 through the router: ``Decimal`` in Python, a JSON number on the wire; an
    unknown partner is a 422 problem."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "CH_2026_8")
    app = FastAPI()
    app.include_router(router)
    http = TestClient(app)
    params: dict[str, str | int] = {"partner_code": "CH", "year": 2026, "month": 8}
    response = http.get("/usda-gats/get_census_exports", params={**params, "hs10_code": "0201"})
    assert response.status_code == 200, response.text
    assert [row["value"] for row in response.json()["data"]] == [
        r["value"] for r in _recorded(EXPORTS, "CH_2026_8") if str(r["hS10Code"]).startswith("0201")
    ]
    assert all(_json_number(row["value"]) for row in response.json()["data"])
    replay_fixture(COUNTRY_LIST, "all")
    rejected = http.get("/usda-gats/get_census_exports", params={**params, "partner_code": "ZZ"})
    assert rejected.status_code == 422
    assert rejected.json()["title"] == "UnknownCode"
    releases = http.get("/usda-gats/get_census_release_dates", params={"product_type": "X"})
    assert releases.status_code == 200
    assert releases.json()["meta"]["request"] == {"product_type": "X"}
    year = http.get(
        "/usda-gats/get_census_release_dates",
        params={"product_type": "X", "statistical_year_month": "2025"},
    )
    assert year.status_code == 200, year.text
    assert len(year.json()["data"]) == 12
    assert year.json()["meta"]["request"] == {
        "product_type": "X",
        "statistical_year_month": "2025",
    }
    replay_fixture(DISTRICT_EXPORTS, "IC_2026_8")
    district: dict[str, str | int] = {
        "partner_code": "IC",
        "year": 2026,
        "month": 8,
        "customs_district_id": 10,
    }
    new_york = http.get("/usda-gats/get_customs_district_exports", params=district)
    assert new_york.status_code == 200, new_york.text
    assert len(new_york.json()["data"]) == 16
    assert {row["customs_district_id"] for row in new_york.json()["data"]} == {10}
    replay_fixture(DISTRICT_LIST, "all")
    unknown = http.get(
        "/usda-gats/get_customs_district_exports", params={**district, "customs_district_id": 12}
    )
    assert unknown.status_code == 422
    assert unknown.json()["title"] == "UnknownCode"
    discontinued = http.get(
        "/usda-gats/get_census_exports", params={**params, "partner_code": "GC"}
    )
    assert discontinued.status_code == 200, "a leaf's month is no data, not an error"
    assert discontinued.json()["data"] == []
    assert discontinued.json()["meta"]["notes"][0].startswith("partner_code 'GC'")


SERIES_NOTE = (
    "the rows run month by month, oldest first, and the rows shown are the newest; filter "
    "by hs10_code, a full code or a prefix such as the chapter '03', or ask for fewer "
    "months to see the rest"
)
DISTRICT_SERIES_NOTE = (
    "the rows run month by month, oldest first, and the rows shown are the newest; filter "
    "by hs10_code, a full code or a prefix such as the chapter '03', or by "
    "customs_district_id, e.g. 10 (NEW YORK, N.Y.), or ask for fewer months to see the rest"
)
RELEASED_2026_07 = "2026-09-03T08:00:00"
"""``releaseTimeStamp`` of ``"202607"`` in both recorded release lists, as upstream wrote it."""
IC_MONTHS = ("IC_2026_7", "IC_2026_8")
SERIES_TASKS: list[Callable[..., Any]] = [
    tasks.get_census_export_series,
    tasks.get_census_import_series,
    tasks.get_census_reexport_series,
    tasks.get_customs_district_export_series,
    tasks.get_customs_district_import_series,
    tasks.get_customs_district_reexport_series,
]
DISTRICT_SERIES_TASKS = SERIES_TASKS[3:]


def _ic_url(path: str, month: int) -> str:
    return f"{BASE_URL}/api/gats/{path}/partnerCode/IC/year/2026/month/{month}"


def _answering(
    respx_mock: respx.MockRouter, method: str, host: str, answers: dict[str, FixtureResponse]
) -> respx.Route:
    """One route for ``method`` on ``host`` that answers each path of ``answers`` with its
    recorded status, headers and body, as ``replay_fixture`` does; a path not in
    ``answers`` matches no route and fails the test. Each body is a recorded answer served
    in memory (conventions §10, kind 3)."""

    def answer(request: httpx.Request) -> httpx.Response:
        response = answers[request.url.path]
        return httpx.Response(response.status, headers=response.headers, content=response.content)

    route = respx_mock.route(method=method, host=host, path__in=tuple(answers))
    return route.mock(side_effect=answer)


def _replay_months(respx_mock: respx.MockRouter, endpoint: str, *cases: str) -> respx.Route:
    """Mount the recorded months ``cases`` of ``endpoint`` on one route, so that
    ``sent_urls(route)`` lists a series' requests in the order they were sent.

    ``replay_fixture`` mounts one route per fixture, which shows what each route received
    but not the order across them. This route answers every request with the recorded
    exchange of its path, for the recorded method, as ``replay_fixture`` does; a path
    none of ``cases`` recorded matches no route and fails the test. Each body is a
    recorded answer served in memory at its own path (conventions §10, kind 3)."""
    recorded = [load_fixture(FIXTURES / endpoint / f"{case}.json") for case in cases]
    answers = {httpx.URL(fixture.request.url).path: fixture.response for fixture in recorded}
    ((method, host),) = {
        (fixture.request.method, httpx.URL(fixture.request.url).host) for fixture in recorded
    }
    return _answering(respx_mock, method, host, answers)


def _answer_months(
    respx_mock: respx.MockRouter, endpoint: str, case: str, *urls: str
) -> respx.Route:
    """Mount ``urls`` on one route that answers each with the recorded exchange ``case``
    of ``endpoint``, its status, headers and body, for the recorded method: the variant of
    ``_replay_months`` for months nothing was recorded for.

    NOT RECORDED for ``urls``: each gets the answer recorded for another request, e.g. the
    empty list GATS sent for Bouvet Island (``BV``) in August 2026, so a test that uses it
    names the condition under which GATS answers alike at its URLs, or says that it asserts
    only what was sent (conventions §10, kind 3). ``urls`` share the recorded request's
    host."""
    fixture = load_fixture(FIXTURES / endpoint / f"{case}.json")
    (host,) = {httpx.URL(url).host for url in (fixture.request.url, *urls)}
    answers = {httpx.URL(url).path: fixture.response for url in urls}
    return _answering(respx_mock, fixture.request.method, host, answers)


def _months_recorded(endpoint: str, *cases: str) -> list[tuple[object, object]]:
    """``(date, hS10Code)`` of every recorded record of ``cases``, in the order given."""
    return [(r["date"], r["hS10Code"]) for case in cases for r in _recorded(endpoint, case)]


@pytest.mark.parametrize(
    ("task", "endpoint", "fixture", "release_list", "release_url", "path", "counts"),
    [
        (
            tasks.get_census_export_series,
            "GATSData_GetCensusExports",
            EXPORTS,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            "censusExports",
            (105, 92),
        ),
        (
            tasks.get_census_import_series,
            "GATSData_GetCensusImport",
            IMPORTS,
            IMPORT_RELEASES,
            IMPORT_RELEASES_URL,
            "censusImports",
            (83, 74),
        ),
        (
            tasks.get_census_reexport_series,
            "GATSData_GetCensusReExports",
            RE_EXPORTS,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            "censusReExports",
            (19, 12),
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
def test_census_series_tasks(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    endpoint: str,
    fixture: str,
    release_list: str,
    release_url: str,
    path: str,
    counts: tuple[int, int],
) -> None:
    """Iceland over July and August 2026: the release list once, then one request per
    month, oldest first, and every record of both months in one list, in month order and
    upstream order within a month. Only the right release list is mounted: the imports
    list for imports, the exports list for exports and, by assumption, re-exports, whose
    series takes no vintage from it."""
    releases = replay_fixture(release_list, "all")
    data = _replay_months(respx_mock, fixture, *IC_MONTHS)
    result = task("IC", start_year=2026, start_month=7, end_year=2026, end_month=8)
    july, august = counts
    assert len(result.data) == july + august == len(_months_recorded(fixture, *IC_MONTHS))
    assert [(r.date, r.hs10_code) for r in result.data] == _months_recorded(fixture, *IC_MONTHS)
    assert [r.date for r in result.data] == ["202607"] * july + ["202608"] * august
    assert {r.country_code for r in result.data} == {"IC"}
    assert isinstance(result.data[0].value, Decimal)
    assert sent_urls(data) == [_ic_url(path, 7), _ic_url(path, 8)], "oldest month first"
    assert (releases.call_count, data.call_count) == (1, 2)
    assert sent_urls(releases) == [release_url]
    assert result.meta.source == "usda-gats"
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {
        "partner_code": "IC",
        "start_year": 2026,
        "start_month": 7,
        "end_year": 2026,
        "end_month": 8,
    }
    newer = _release_time(release_list, "202608")
    older = _release_time(release_list, "202607")
    assert (older, newer) == (RELEASED_2026_07, RELEASED_2026_08)
    if task is tasks.get_census_reexport_series:
        _no_vintage(result.meta)
    else:
        assert result.meta.vintage == RELEASED_2026_08, "the newer of the two months' releases"
        _published_naive(result.meta)
    assert result.meta.total is None


@pytest.mark.parametrize(
    ("task", "endpoint", "fixture", "release_list", "path", "counts"),
    [
        (
            tasks.get_customs_district_export_series,
            "GATSData_GetCustomsDistrictsExports",
            DISTRICT_EXPORTS,
            EXPORT_RELEASES,
            "customsDistrictExports",
            (123, 107),
        ),
        (
            tasks.get_customs_district_import_series,
            "GATSData_GetCustomsDistrictsImports",
            DISTRICT_IMPORTS,
            IMPORT_RELEASES,
            "customsDistrictImports",
            (133, 123),
        ),
        (
            tasks.get_customs_district_reexport_series,
            "GATSData_GetCustomsDistrictsReExports",
            DISTRICT_RE_EXPORTS,
            EXPORT_RELEASES,
            "customsDistrictReExports",
            (19, 13),
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
def test_customs_district_series_tasks(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    endpoint: str,
    fixture: str,
    release_list: str,
    path: str,
    counts: tuple[int, int],
) -> None:
    """Iceland by US customs district over July and August 2026: the release list once, then
    one request per month, oldest first, and every record of both months with its month and its
    district, in month order and upstream order within a month. ``customs_district_id``
    keeps both months' records of its district and sends nothing. Only the list the flow
    checks is mounted, another flow's, so the series takes no vintage from it."""
    releases = replay_fixture(release_list, "all")
    data = _replay_months(respx_mock, fixture, *IC_MONTHS)
    result = task("IC", start_year=2026, start_month=7, end_year=2026, end_month=8)
    july, august = counts
    assert [r.date for r in result.data] == ["202607"] * july + ["202608"] * august
    assert [(r.date, r.customs_district_id, r.hs10_code) for r in result.data] == [
        (r["date"], r["customsDistrictId"], r["hS10Code"])
        for case in IC_MONTHS
        for r in _recorded(fixture, case)
    ]
    new_york = task(
        "IC", start_year=2026, start_month=7, end_year=2026, end_month=8, customs_district_id=10
    )
    assert new_york.data == [r for r in result.data if r.customs_district_id == 10]
    assert {r.date for r in new_york.data} == {"202607", "202608"}
    assert sent_urls(data) == [_ic_url(path, 7), _ic_url(path, 8)], "oldest month first"
    assert releases.call_count == 1
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {
        "partner_code": "IC",
        "start_year": 2026,
        "start_month": 7,
        "end_year": 2026,
        "end_month": 8,
    }
    assert set(result.meta.names["customs_district_id"]) == {
        str(r.customs_district_id) for r in result.data
    }
    _no_vintage(result.meta)


def test_hs10_code_filters_every_month_of_a_series(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """Fish (chapter 03) from Iceland: 42 records in July, 43 in August; fillets (0304) 25
    and 23. The filter applies to each month after its request and is never sent."""
    replay_fixture(IMPORT_RELEASES, "all")
    data = _replay_months(respx_mock, IMPORTS, *IC_MONTHS)
    for hs10_code, expected in [
        ("03", {"202607": 42, "202608": 43}),
        ("0304", {"202607": 25, "202608": 23}),
    ]:
        result = tasks.get_census_import_series(
            "IC", start_year=2026, start_month=7, end_year=2026, end_month=8, hs10_code=hs10_code
        )
        assert [(r.date, r.hs10_code) for r in result.data] == [
            pair
            for pair in _months_recorded(IMPORTS, *IC_MONTHS)
            if str(pair[1]).startswith(hs10_code)
        ]
        assert Counter(r.date for r in result.data) == expected
        assert result.meta.request["hs10_code"] == hs10_code
        assert result.meta.vintage == RELEASED_2026_08
    none = tasks.get_census_import_series(
        "IC", start_year=2026, start_month=7, end_year=2026, end_month=8, hs10_code="99"
    )
    assert none.data == []
    assert none.meta.vintage == RELEASED_2026_08, "the months' releases, data or none"
    sent = [_ic_url("censusImports", 7), _ic_url("censusImports", 8)]
    assert sent_urls(data) == sent, "the filter is not sent upstream, the months cached"


def test_a_one_month_series_answers_what_the_month_task_answers(
    replay_fixture: ReplayFixture,
) -> None:
    """A range of one month is the month task's records, endpoint and vintage; only
    ``meta.request`` differs, by its parameters. A case without a release list is a task
    whose list is another flow's, so it states no vintage."""
    cases: list[tuple[Callable[..., Any], Callable[..., Any], str, str, str | None, str]] = [
        (
            tasks.get_census_export_series,
            tasks.get_census_exports,
            "GATSData_GetCensusExports",
            EXPORTS,
            EXPORT_RELEASES,
            "CH",
        ),
        (
            tasks.get_census_import_series,
            tasks.get_census_imports,
            "GATSData_GetCensusImport",
            IMPORTS,
            IMPORT_RELEASES,
            "CH",
        ),
        (
            tasks.get_census_reexport_series,
            tasks.get_census_reexports,
            "GATSData_GetCensusReExports",
            RE_EXPORTS,
            None,
            "IC",
        ),
        (
            tasks.get_customs_district_export_series,
            tasks.get_customs_district_exports,
            "GATSData_GetCustomsDistrictsExports",
            DISTRICT_EXPORTS,
            None,
            "IC",
        ),
        (
            tasks.get_customs_district_import_series,
            tasks.get_customs_district_imports,
            "GATSData_GetCustomsDistrictsImports",
            DISTRICT_IMPORTS,
            None,
            "IC",
        ),
        (
            tasks.get_customs_district_reexport_series,
            tasks.get_customs_district_reexports,
            "GATSData_GetCustomsDistrictsReExports",
            DISTRICT_RE_EXPORTS,
            None,
            "IC",
        ),
    ]
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(IMPORT_RELEASES, "all")
    for series_task, month_task, endpoint, fixture, release_list, partner in cases:
        data = replay_fixture(fixture, f"{partner}_2026_8")
        series = series_task(partner, start_year=2026, start_month=8, end_year=2026, end_month=8)
        month = month_task(partner, 2026, 8)
        assert series.data == month.data
        assert len(series.data) == len(_recorded(fixture, f"{partner}_2026_8"))
        assert series.meta.endpoint == month.meta.endpoint == endpoint
        if release_list is None:
            _no_vintage(series.meta)
            _no_vintage(month.meta)
        else:
            vintage = _release_time(release_list, "202608")
            assert series.meta.vintage == month.meta.vintage == vintage
            _published_naive(series.meta)
        assert series.meta.request == {
            "partner_code": partner,
            "start_year": 2026,
            "start_month": 8,
            "end_year": 2026,
            "end_month": 8,
        }
        assert data.call_count == 1, "the series' month is the cache's"


def test_a_series_vintage_is_the_newest_release_among_its_months(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The annual revision re-released 2025-12 on 2026-06-24, after January's and
    February's releases, so 2025-12 to 2026-02 carries the revision's time, not the end
    month's. NOT RECORDED: no answer for Iceland in those months is recorded, so the data
    route serves each the recorded empty answer of a listed partner without trade, Bouvet
    Island (``BV``) in August 2026, and the test asserts of those months only what was sent,
    across the year's end, with the vintage that the recorded exports list gives
    (conventions §10, kind 3)."""
    replay_fixture(EXPORT_RELEASES, "all")
    urls = [
        f"{BASE_URL}/api/gats/censusExports/partnerCode/IC/year/2025/month/12",
        f"{BASE_URL}/api/gats/censusExports/partnerCode/IC/year/2026/month/1",
        f"{BASE_URL}/api/gats/censusExports/partnerCode/IC/year/2026/month/2",
    ]
    months = _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", *urls)
    result = tasks.get_census_export_series(
        "IC", start_year=2025, start_month=12, end_year=2026, end_month=2
    )
    december = _release_time(EXPORT_RELEASES, "202512")
    assert december == "2026-06-24T08:00:00"
    assert _release_time(EXPORT_RELEASES, "202601") == "2026-03-12T08:00:00"
    assert _release_time(EXPORT_RELEASES, "202602") == "2026-04-02T08:00:00"
    assert result.meta.vintage == december
    assert sent_urls(months) == urls


@pytest.mark.parametrize("task", SERIES_TASKS, ids=[t.__name__ for t in SERIES_TASKS])
def test_series_arguments_are_checked_before_any_request(
    respx_mock: respx.MockRouter, task: Callable[..., Any]
) -> None:
    """respx is active with no routes mounted, so any upstream call would fail loudly."""
    with pytest.raises(InvalidRequestError) as after:
        task("IC", start_year=2026, start_month=8, end_year=2026, end_month=7)
    assert after.value.message == (
        "the range starts at 2026-08, after its end 2026-07. Nothing was sent. Pass the "
        "earlier month as start_year and start_month, e.g. start_year=2026, start_month=6, "
        "end_year=2026, end_month=8."
    )
    with pytest.raises(InvalidRequestError) as span:
        task("IC", start_year=2021, start_month=8, end_year=2026, end_month=8)
    assert span.value.message.startswith(
        "2021-08 to 2026-08 is 61 months; one call fetches at most 60 months. Nothing was sent."
    )
    for start_month, end_month in [(0, 8), (6, 13)]:
        with pytest.raises(InvalidRequestError, match="month must be a whole number from 1"):
            task("IC", start_year=2026, start_month=start_month, end_year=2026, end_month=end_month)
    with pytest.raises(InvalidRequestError, match="four-digit year such as 2026, got 26"):
        task("IC", start_year=26, start_month=6, end_year=2026, end_month=8)
    with pytest.raises(InvalidRequestError, match="four-digit year such as 2026, got 20260"):
        task("IC", start_year=2026, start_month=6, end_year=20260, end_month=8)
    after = task("D1", start_year=2026, start_month=6, end_year=2026, end_month=8)
    assert after.data == []
    (note,) = after.meta.notes
    assert note.startswith("partner_code 'D1' (Denmark) was discontinued in 198712")
    assert "so 2026-06 (202606) to 2026-08 (202608) answer the empty list. Nothing was sent." in (
        note
    ), "every month after the leaf's last: the whole range unsent"
    assert note.endswith("Listed under the same name: 9U, DA (discontinued 198712).")
    assert after.meta.retrieved_at == COUNTRIES_FETCHED
    assert (after.meta.vintage, after.meta.published_at) == (None, None)
    with pytest.raises(InvalidRequestError, match="partner_code must be a two-character"):
        task(1, start_year=2026, start_month=6, end_year=2026, end_month=8)
    with pytest.raises(UnknownCode, match=r"Did you mean IC \(Iceland\)"):
        task("ISL", start_year=2026, start_month=6, end_year=2026, end_month=8)
    with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits"):
        task("IC", start_year=2026, start_month=6, end_year=2026, end_month=8, hs10_code="03.04")
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize(
    ("task", "endpoint", "release_list", "asked", "flow"),
    [
        (tasks.get_census_export_series, EXPORTS, EXPORT_RELEASES, "exports", "exports"),
        (tasks.get_census_import_series, IMPORTS, IMPORT_RELEASES, "imports", "imports"),
        (tasks.get_census_reexport_series, RE_EXPORTS, EXPORT_RELEASES, "re-exports", "exports"),
    ],
    ids=["exports", "imports", "re_exports"],
)
def test_a_series_with_a_month_not_released_is_refused_whole(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    endpoint: str,
    release_list: str,
    asked: str,
    flow: str,
) -> None:
    """The release lists end at 202608, so a range ending 2026-09 is refused before any
    data request, naming 202609 and 202608, rather than trimmed to the months released,
    and the refusal says that the list was read and no data requested (way P2). The
    longest range, 60 months, passes the span check and meets the same refusal. A range
    with several months missing is refused at the first: 2026-08 to 2026-10 at 202609, not
    its end 202610."""
    releases = replay_fixture(release_list, "all")
    data = _replay_months(respx_mock, endpoint, *IC_MONTHS)
    with pytest.raises(NotFoundError) as info:
        task("IC", start_year=2026, start_month=7, end_year=2026, end_month=9)
    message = info.value.message
    assert message.startswith(
        f"GATS has no Census {asked} for 202609, in the requested range 202607 to 202609: it "
        f"is not released yet: the latest {flow} month released is 202608"
    )
    assert "A series is refused whole, never trimmed to the months released" in message
    assert ("GATS publishes no release list for re-exports" in message) is (asked != flow)
    assert f"{READ} It was fetched at " in message
    assert "api.fas.usda.gov" not in message
    with pytest.raises(NotFoundError) as longest:
        task("IC", start_year=2021, start_month=10, end_year=2026, end_month=9)
    assert "for 202609, in the requested range 202110 to 202609" in longest.value.message
    assert f"{READ} It was fetched at " in longest.value.message, "from the cache"
    with pytest.raises(NotFoundError) as beyond:
        task("IC", start_year=2026, start_month=8, end_year=2026, end_month=10)
    assert beyond.value.message.startswith(
        f"GATS has no Census {asked} for 202609, in the requested range 202608 to 202610: "
        f"it is not released yet: the latest {flow} month released is 202608"
    ), "the first month missing, not the end month"
    assert (releases.call_count, data.call_count) == (1, 0)
    assert respx_mock.calls.call_count == 1, "the release list, then no data request"


@pytest.mark.parametrize(
    ("task", "release_list", "flow", "operation"),
    [
        (
            tasks.get_census_export_series,
            EXPORT_RELEASES,
            "exports",
            "GATSData_GetCensusExportDataReleaseInfo",
        ),
        (
            tasks.get_census_import_series,
            IMPORT_RELEASES,
            "imports",
            "GATSData_GetCensusImportDataReleaseInfo",
        ),
    ],
    ids=["exports", "imports"],
)
def test_a_series_passes_over_the_months_before_the_data_with_a_note(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    release_list: str,
    flow: str,
    operation: str,
) -> None:
    """1966-11 to 1967-02: both lists begin at 196701, so the series passes over 196611 and
    196612 without a request and names them in a note, and fetches 196701 and 196702, as
    the month task answers each (way P2). NOT RECORDED: no answer for Iceland in 1967 is
    recorded, so each month is served the recorded empty exports answer of a listed partner
    without trade, Bouvet Island (``BV``) in August 2026, and both cases assert of those
    months only what was sent, with the note and the vintage that the recorded release list
    of the flow gives (conventions §10, kind 3)."""
    replay_fixture(release_list, "all")
    path = "censusExports" if flow == "exports" else "censusImports"
    urls = [f"{BASE_URL}/api/gats/{path}/partnerCode/IC/year/1967/month/{m}" for m in (1, 2)]
    months = _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", *urls)
    result = task("IC", start_year=1966, start_month=11, end_year=1967, end_month=2)
    assert (
        f"GATS holds no Census {flow} for 196611 to 196612: {operation} lists 716 months, "
        "196701 to 202608, and none of them, so the series passed them over without a data "
        "request."
    ) in result.meta.notes
    assert sent_urls(months) == urls
    assert result.meta.vintage == max(
        str(_release_time(release_list, code)) for code in ("196701", "196702")
    )


def test_the_re_export_series_refuses_a_month_before_the_data(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The re-exports read the exports list, another flow's, so they keep refusing a month
    that it lacks, before 1967 too, at the first, naming the list read and the assumption,
    with no data request."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    with pytest.raises(NotFoundError) as before:
        tasks.get_census_reexport_series(
            "IC", start_year=1966, start_month=11, end_year=1967, end_month=2
        )
    message = before.value.message
    assert message.startswith(
        "GATS has no Census re-exports for 196611, in the requested range 196611 to 196702: "
        "the exports data starts at 196701"
    ), "the first month missing, the start"
    assert (
        f"the package read the exports list and assumes that it holds for re-exports. {READ}"
    ) in message
    assert sent_urls(releases) == [EXPORT_RELEASES_URL]
    assert respx_mock.calls.call_count == 1


def test_a_series_passes_over_a_leafs_months_after_its_last(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """``D1`` (Denmark) over 1987-06 to 1988-01: the series fetches the seven months to its
    last, 198712, and passes over 1988-01 without a request, in a note that keeps the words
    of the refusal it replaced. NOT RECORDED: no answer for Denmark in 1987 is recorded, so
    each month is served the recorded empty answer of a listed partner without trade, Bouvet
    Island (``BV``) in August 2026, and the test asserts of those months only what was sent,
    with the note and the vintage that the recorded exports list gives (conventions §10,
    kind 3)."""
    replay_fixture(EXPORT_RELEASES, "all")
    urls = [
        f"{BASE_URL}/api/gats/censusExports/partnerCode/D1/year/1987/month/{m}"
        for m in range(6, 13)
    ]
    months = _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", *urls)
    result = tasks.get_census_export_series(
        "D1", start_year=1987, start_month=6, end_year=1988, end_month=1
    )
    discontinued = "partner_code 'D1' (Denmark) was discontinued in 198712"
    (note,) = [text for text in result.meta.notes if text.startswith(discontinued)]
    assert "so 1988-01 (198801) adds no rows and was not requested." in note
    assert note.endswith("Listed under the same name: 9U, DA (discontinued 198712).")
    assert sent_urls(months) == urls
    assert result.meta.vintage == max(
        str(_release_time(EXPORT_RELEASES, f"1987{m:02d}")) for m in range(6, 13)
    )


def test_a_district_series_applies_both_filters_after_each_months_request(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """Fish fillets (``0304``) from Iceland over July and August 2026: 56 and 51 records
    over every district, 13 and 13 through New York (district 10). Both filters apply to
    each month after its request, are recorded in ``meta.request`` and are never sent, and the
    answer names the district asked for."""
    replay_fixture(IMPORT_RELEASES, "all")
    data = _replay_months(respx_mock, DISTRICT_IMPORTS, *IC_MONTHS)
    summer: dict[str, Any] = {
        "start_year": 2026,
        "start_month": 7,
        "end_year": 2026,
        "end_month": 8,
    }
    fillets = tasks.get_customs_district_import_series("IC", **summer, hs10_code="0304")
    assert Counter(r.date for r in fillets.data) == {"202607": 56, "202608": 51}
    both = tasks.get_customs_district_import_series(
        "IC", **summer, hs10_code="0304", customs_district_id=10
    )
    assert both.data == [r for r in fillets.data if r.customs_district_id == 10]
    assert Counter(r.date for r in both.data) == {"202607": 13, "202608": 13}
    assert both.meta.request == {
        "partner_code": "IC",
        **summer,
        "hs10_code": "0304",
        "customs_district_id": 10,
    }
    assert both.meta.names["customs_district_id"] == {"10": "NEW YORK, N.Y."}
    none = tasks.get_customs_district_import_series("IC", **summer, customs_district_id=99)
    assert none.data == [], "a listed district without imports from Iceland"
    path = "customsDistrictImports"
    assert sent_urls(data) == [_ic_url(path, 7), _ic_url(path, 8)], "no filter sent, months cached"


@pytest.mark.parametrize(
    "task", DISTRICT_SERIES_TASKS, ids=[t.__name__ for t in DISTRICT_SERIES_TASKS]
)
def test_a_district_series_refuses_a_district_that_is_no_integer_before_any_request(
    respx_mock: respx.MockRouter, task: Callable[..., Any]
) -> None:
    """A text is no id of the list, whatever GATS's list holds by now, and is refused as the
    month task refuses it; respx is active with no route mounted."""
    august: dict[str, Any] = {
        "start_year": 2026,
        "start_month": 8,
        "end_year": 2026,
        "end_month": 8,
    }
    with pytest.raises(InvalidRequestError, match="customs_district_id must be an integer"):
        task("IC", **august, customs_district_id="10")
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize(
    ("task", "release_list", "release_url", "asked", "flow"),
    [
        (
            tasks.get_customs_district_export_series,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            "customs-district exports",
            "exports",
        ),
        (
            tasks.get_customs_district_import_series,
            IMPORT_RELEASES,
            IMPORT_RELEASES_URL,
            "customs-district imports",
            "imports",
        ),
        (
            tasks.get_customs_district_reexport_series,
            EXPORT_RELEASES,
            EXPORT_RELEASES_URL,
            "customs-district re-exports",
            "exports",
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
def test_a_district_series_refuses_every_month_its_list_lacks(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    release_list: str,
    release_url: str,
    asked: str,
    flow: str,
) -> None:
    """The district series read the Census list of their flow, another flow's list, so a range
    is refused whole at the first month that the list lacks, after its latest, 202608, and
    before its first, 196701, alike, naming the list read and the assumption, as the re-export
    series is. No data route is mounted, so a data request would fail."""
    releases = replay_fixture(release_list, "all")
    assumed = (
        f"GATS publishes no release list for {asked}: the package read the {flow} list and "
        f"assumes that it holds for {asked}. {READ}"
    )
    with pytest.raises(NotFoundError) as after:
        task("IC", start_year=2026, start_month=8, end_year=2026, end_month=10)
    assert after.value.message.startswith(
        f"GATS has no Census {asked} for 202609, in the requested range 202608 to 202610: it "
        f"is not released yet: the latest {flow} month released is 202608"
    )
    assert "A series is refused whole, never trimmed to the months released" in after.value.message
    assert assumed in after.value.message
    with pytest.raises(NotFoundError) as before:
        task("IC", start_year=1966, start_month=11, end_year=1967, end_month=2)
    assert before.value.message.startswith(
        f"GATS has no Census {asked} for 196611, in the requested range 196611 to 196702: the "
        f"{flow} data starts at 196701"
    )
    assert assumed in before.value.message
    assert sent_urls(releases) == [release_url]
    assert respx_mock.calls.call_count == 1, "the release list, then no data request"


def test_a_quota_spent_mid_series_returns_none_of_its_months(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    over_rate_limit: httpx.Response,
) -> None:
    """Iceland's exports over July and August 2026: July answers as recorded, August with
    a 429, and the series raises ``RateLimitError`` with the gateway's wait and returns
    nothing, not July's 105 records. The wait is read through the client, so it is the
    snapshot's from now, ``Retry-After``'s 3151 s give or take ``CLOCK_SLACK``: a fraction
    under, or over where this host's clock steps back. NOT RECORDED here (conventions §10,
    kind 3): GATS has no recorded 429, so August's answer is the 429 that psd recorded,
    served in memory at August's path behind the same gateway, which answers a spent quota
    alike on every path behind it. Not marked ``rate_limited``: the error is ``classify``'s
    reading of the 429 itself, which the plugin leaves on, not the quota policy's pause,
    which it turns off."""
    releases = replay_fixture(EXPORT_RELEASES, "all")
    july = _replay_months(respx_mock, EXPORTS, "IC_2026_7")
    august = respx_mock.get(_ic_url("censusExports", 8)).mock(return_value=over_rate_limit)
    with pytest.raises(RateLimitError) as info:
        tasks.get_census_export_series(
            "IC", start_year=2026, start_month=7, end_year=2026, end_month=8
        )
    assert info.value.retry_after is not None
    slack = CLOCK_SLACK.total_seconds()
    assert 3151 - slack <= info.value.retry_after <= 3151 + slack
    assert "OVER_RATE_LIMIT: You have exceeded your rate limit" in info.value.message
    assert info.value.message.endswith(
        "The series stopped at 2026-08 after 1 period answered, 2026-07, and returns nothing."
    ), "core's fetch_periods names the months answered before the failure"
    assert sent_urls(july) == [_ic_url("censusExports", 7)]
    assert sent_urls(august) == [_ic_url("censusExports", 8)], "sent once, not retried"
    assert releases.call_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "endpoint", "fixture", "release_list", "total", "cut"),
    [
        (
            "usda_gats_get_census_export_series",
            "GATSData_GetCensusExports",
            EXPORTS,
            EXPORT_RELEASES,
            777,
            200,
        ),
        (
            "usda_gats_get_census_import_series",
            "GATSData_GetCensusImport",
            IMPORTS,
            IMPORT_RELEASES,
            3294,
            177,
        ),
    ],
    ids=["exports", "imports"],
)
async def test_the_series_tools_name_the_filter_and_a_shorter_range_when_cut(
    replay_fixture: ReplayFixture,
    tool: str,
    endpoint: str,
    fixture: str,
    release_list: str,
    total: int,
    cut: int,
) -> None:
    """China in August 2026 alone over MCP: cut at the default cap with a note that says
    the rows run oldest first and names ``hs10_code`` and fewer months (sdk-core ADR-0038), at 200
    exports rows and at 177 imports rows, where the 64 KB cap cuts the wider rows first,
    as the month tools are cut; the chapter filter comes back whole."""
    replay_fixture(release_list, "all")
    data = replay_fixture(fixture, "CH_2026_8")
    arguments: dict[str, object] = {
        "partner_code": "CH",
        "start_year": 2026,
        "start_month": 8,
        "end_year": 2026,
        "end_month": 8,
    }
    payload = await mcp_call(server, tool, arguments)
    shown = len(payload["data"])
    assert shown == cut
    assert payload["note"] == (
        f"showing rows {total - shown + 1} to {total} of {total} (cap: 200 rows or 65536 "
        f"bytes); {SERIES_NOTE}"
    ), "a series shows its newest rows (conventions §8)"
    assert "offset" not in payload["note"], "a series sends requests: no paged cap"
    assert payload["meta"]["endpoint"] == endpoint
    assert payload["meta"]["vintage"] == RELEASED_2026_08
    assert payload["meta"]["published_at"] == payload["meta"]["vintage"]
    assert payload["meta"]["published_at_naive"] is True
    assert payload["meta"]["request"] == arguments
    chapter = await mcp_call(server, tool, {**arguments, "hs10_code": "02"})
    assert "note" not in chapter
    assert {row["hs10_code"][:2] for row in chapter["data"]} == {"02"}
    assert data.call_count == 1, "the narrower filter is the cache's answer"
    with pytest.raises(
        AssertionError, match="error: InvalidRequestError: 2021-08 to 2026-08 is 61"
    ):
        await mcp_call(server, tool, {**arguments, "start_year": 2021})


@pytest.mark.anyio
async def test_the_reexport_series_tool_end_to_end(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """Iceland's re-exports over July and August 2026, 31 rows, arrive whole and in month
    order. No recorded re-export slice reaches the cap, so the cut is shown on the other two
    Census series tools, ``usda_gats_get_census_export_series`` and
    ``usda_gats_get_census_import_series``; this tool carries the same note."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = _replay_months(respx_mock, RE_EXPORTS, *IC_MONTHS)
    arguments: dict[str, object] = {
        "partner_code": "IC",
        "start_year": 2026,
        "start_month": 7,
        "end_year": 2026,
        "end_month": 8,
    }
    payload = await mcp_call(server, "usda_gats_get_census_reexport_series", arguments)
    assert len(payload["data"]) == 31
    assert "note" not in payload
    assert [row["date"] for row in payload["data"]] == ["202607"] * 19 + ["202608"] * 12
    first = _recorded(RE_EXPORTS, "IC_2026_7")[0]
    assert payload["data"][0] == {
        "date": "202607",
        "country_code": "IC",
        "hs10_code": first["hS10Code"],
        "census_uom_id1": first["censusUOMId1"],
        "census_uom_id2": first["censusUOMId2"],
        "fas_converted_uom_id": first["fasConvertedUOMId"],
        "fas_non_converted_uom_id": first["fasNonConvertedUOMId"],
        "quantity1": first["quantity1"],
        "quantity2": first["quantity2"],
        "value": first["value"],
    }, "Decimal values are JSON numbers (sdk-core ADR-0031)"
    assert _json_number(payload["data"][0]["value"])
    assert payload["meta"]["endpoint"] == "GATSData_GetCensusReExports"
    assert (payload["meta"]["vintage"], payload["meta"]["published_at"]) == (None, None)
    assert sent_urls(data) == [_ic_url("censusReExports", 7), _ic_url("censusReExports", 8)]
    for name in (
        "get_census_export_series",
        "get_census_import_series",
        "get_census_reexport_series",
    ):
        cap = tasks.MCP_CAPS[name]
        assert (cap.max_rows, cap.max_bytes, cap.note) == (200, 65536, SERIES_NOTE)
    with pytest.raises(AssertionError, match="error: NotFoundError: GATS has no Census re-exports"):
        await mcp_call(
            server, "usda_gats_get_census_reexport_series", {**arguments, "end_month": 9}
        )


@pytest.mark.anyio
async def test_the_district_series_tools_name_both_filters_and_a_shorter_range_when_cut(
    replay_fixture: ReplayFixture,
) -> None:
    """Exports to China by district in August 2026 alone, 1,697 rows, over MCP: cut at the
    default cap to the newest rows, with a note that says so and names ``hs10_code``,
    ``customs_district_id`` and fewer months, and no ``offset``, since a series sends requests
    (sdk-core ADR-0038, ADR-0061, decision 9). The three tools carry the one note, and both
    filters bring the rows asked for back whole."""
    replay_fixture(EXPORT_RELEASES, "all")
    data = replay_fixture(DISTRICT_EXPORTS, "CH_2026_8")
    tool = "usda_gats_get_customs_district_export_series"
    arguments: dict[str, object] = {
        "partner_code": "CH",
        "start_year": 2026,
        "start_month": 8,
        "end_year": 2026,
        "end_month": 8,
    }
    payload = await mcp_call(server, tool, arguments)
    assert payload["note"] == (
        f"showing rows 1498 to 1697 of 1697 (cap: 200 rows or 65536 bytes); {DISTRICT_SERIES_NOTE}"
    )
    recorded = _recorded(DISTRICT_EXPORTS, "CH_2026_8")
    assert [(row["customs_district_id"], row["hs10_code"]) for row in payload["data"]] == [
        (r["customsDistrictId"], r["hS10Code"]) for r in recorded[-200:]
    ], "the newest rows, in upstream order"
    assert (payload["meta"]["vintage"], payload["meta"]["published_at"]) == (None, None)
    assert payload["meta"]["request"] == arguments
    narrowed = await mcp_call(
        server, tool, {**arguments, "hs10_code": "02", "customs_district_id": 10}
    )
    assert "note" not in narrowed
    assert len(narrowed["data"]) == sum(
        r["customsDistrictId"] == 10 and str(r["hS10Code"]).startswith("02") for r in recorded
    )
    assert data.call_count == 1, "the narrower filters are the cache's answer"
    for name in (
        "get_customs_district_export_series",
        "get_customs_district_import_series",
        "get_customs_district_reexport_series",
    ):
        cap = tasks.MCP_CAPS[name]
        assert (cap.max_rows, cap.max_bytes, cap.keep) == (200, 65536, "last")
        assert cap.note == DISTRICT_SERIES_NOTE


def test_the_series_over_http(replay_fixture: ReplayFixture, respx_mock: respx.MockRouter) -> None:
    """The router serves a series as a GET route with its six parameters: values are JSON
    numbers, a 61-month range is a 422 problem, an unreleased month a 404."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    replay_fixture(EXPORT_RELEASES, "all")
    _replay_months(respx_mock, EXPORTS, *IC_MONTHS)
    app = FastAPI()
    app.include_router(router)
    http = TestClient(app)
    params: dict[str, str | int] = {
        "partner_code": "IC",
        "start_year": 2026,
        "start_month": 7,
        "end_year": 2026,
        "end_month": 8,
    }
    response = http.get("/usda-gats/get_census_export_series", params={**params, "hs10_code": "03"})
    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    assert [(row["date"], row["hs10_code"]) for row in rows] == [
        pair for pair in _months_recorded(EXPORTS, *IC_MONTHS) if str(pair[1]).startswith("03")
    ]
    assert all(_json_number(row["value"]) for row in rows)
    assert response.json()["meta"]["vintage"] == RELEASED_2026_08
    span = http.get("/usda-gats/get_census_export_series", params={**params, "start_year": 2021})
    assert span.status_code == 422
    assert span.json()["title"] == "InvalidRequestError"
    unreleased = http.get("/usda-gats/get_census_export_series", params={**params, "end_month": 9})
    assert unreleased.status_code == 404
    assert unreleased.json()["title"] == "NotFoundError"


SERIES_TOOLS = [
    "usda_gats_get_census_export_series",
    "usda_gats_get_census_import_series",
    "usda_gats_get_census_reexport_series",
    "usda_gats_get_customs_district_export_series",
    "usda_gats_get_customs_district_import_series",
    "usda_gats_get_customs_district_reexport_series",
]
CEILING_REFUSAL = (
    "the series ceiling, --series-months on the MCP server, must be a whole number of "
    "months from 1 to 60, got {!r}."
)


def _ic_export_urls(start_year: int, start_month: int, count: int) -> list[str]:
    """The exports URLs of ``count`` months for Iceland from the start month on, in order."""
    first = start_year * 12 + start_month - 1
    months = [(index // 12, index % 12 + 1) for index in range(first, first + count)]
    return [
        f"{BASE_URL}/api/gats/censusExports/partnerCode/IC/year/{year}/month/{month}"
        for year, month in months
    ]


@pytest.fixture
def restore_series_ceiling() -> Iterator[None]:
    """The series ceiling is process-wide: a test that sets it leaves the Python API's,
    ``SERIES.most``, for the tests after it."""
    yield
    tasks.SERIES.set(tasks.SERIES.most)


def test_the_series_ceiling_is_cores_one_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    """One ``Ceiling`` of core's holds the series' ceiling (sdk-core ADR-0054): 60 months in
    Python and over HTTP, the MCP server's 24 and ``--series-months`` to set another, its
    two hooks the tool set's, and the package's own ``series_ceiling`` and
    ``set_series_ceiling`` gone. The help is compared as plain text, so the test pins its
    colors and its width."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setenv("COLUMNS", "100")
    ceiling = tasks.SERIES
    assert isinstance(ceiling, Ceiling)
    assert (ceiling.most, ceiling.unit, ceiling.mcp, ceiling.option, ceiling.source) == (
        60,
        "months",
        24,
        "--series-months",
        "usda-gats",
    )
    assert ceiling.value == 60
    assert tasks.mcp_add_options == ceiling.add_options
    assert tasks.mcp_apply_options == ceiling.apply_options
    assert not hasattr(tasks, "series_ceiling")
    assert not hasattr(tasks, "set_series_ceiling")
    parser = build_parser(server.name, add_options=tasks.mcp_add_options)
    assert parser.parse_args([]).series_months == 24
    assert parser.parse_args(["--series-months", "36"]).series_months == 36
    assert (
        "--series-months MONTHS most months one tool call fetches, 1 to 60 (default 24); "
        "one request per month, so 60 months take about a minute of calls"
    ) in " ".join(parser.format_help().split())


@pytest.mark.anyio
@pytest.mark.usefixtures("restore_series_ceiling")
async def test_the_mcp_server_refuses_a_series_beyond_its_ceiling_before_any_request(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """``mcp_apply_options`` with the default, 24, sets the ceiling: a 25-month call to each
    series tool is refused before any request (respx is active with no route mounted),
    naming 24 and ``--series-months``, in core's words; the ceiling is process-wide, so a
    Python call in the same process meets it too. 24 months pass. NOT RECORDED: no answer
    for Iceland in those 24 months is recorded, so each is served the recorded empty answer
    of a listed partner without trade, Bouvet Island (``BV``) in August 2026, and the test
    asserts of those months only what was sent, the release list read once and the 24
    months' URLs oldest first (conventions §10, kind 3)."""
    tasks.mcp_apply_options(argparse.Namespace(series_months=24))
    assert tasks.SERIES.value == 24
    arguments: dict[str, object] = {
        "partner_code": "IC",
        "start_year": 2024,
        "start_month": 8,
        "end_year": 2026,
        "end_month": 8,
    }
    refusal = (
        "2024-08 to 2026-08 is 25 months; one call fetches at most 24 months, the ceiling set "
        "for this process (the MCP server starts with 24 by default; --series-months raises "
        "it, up to 60). Nothing was sent. Ask for a shorter range, or for consecutive ranges "
        "of at most 24 months one after another."
    )
    for tool in SERIES_TOOLS:
        with pytest.raises(AssertionError) as info:
            await mcp_call(server, tool, arguments)
        assert str(info.value) == f"error: InvalidRequestError: {refusal}", tool
    with pytest.raises(InvalidRequestError) as python:
        await tasks.get_census_export_series.async_fn(
            "IC", start_year=2024, start_month=8, end_year=2026, end_month=8
        )
    assert python.value.message == refusal
    assert respx_mock.calls.call_count == 0, "refused before any request"
    releases = replay_fixture(EXPORT_RELEASES, "all")
    urls = _ic_export_urls(2024, 9, 24)
    months = _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", *urls)
    await mcp_call(server, "usda_gats_get_census_export_series", {**arguments, "start_month": 9})
    assert (releases.call_count, sent_urls(months)) == (1, urls)


@pytest.mark.usefixtures("restore_series_ceiling")
def test_a_ceiling_set_from_python_is_refused_in_the_same_words(
    respx_mock: respx.MockRouter,
) -> None:
    """A Python caller that sets the ceiling to 12, with no MCP server in the process, meets
    the refusal the MCP server gives: the ceiling set for this process, the MCP server's
    default and ``--series-months``, each true for that caller too. Refused before any
    request (respx is active with no route mounted)."""
    tasks.SERIES.set(12)
    with pytest.raises(InvalidRequestError) as info:
        tasks.get_census_import_series(
            "IC", start_year=2025, start_month=8, end_year=2026, end_month=8
        )
    assert info.value.message == (
        "2025-08 to 2026-08 is 13 months; one call fetches at most 12 months, the ceiling set "
        "for this process (the MCP server starts with 24 by default; --series-months raises "
        "it, up to 60). Nothing was sent. Ask for a shorter range, or for consecutive ranges "
        "of at most 12 months one after another."
    )
    assert respx_mock.calls.call_count == 0, "refused before any request"


@pytest.mark.usefixtures("restore_series_ceiling")
def test_the_python_api_spans_60_months(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """With no MCP options applied, and with ``--series-months 60``, a 60-month Python call
    passes the span check and sends one request per month, oldest first, and 61 months
    are refused with the Python API's message, which names no MCP server. NOT RECORDED:
    the months are served the recorded empty answer of ``BV`` in August 2026, as above, and
    the test asserts of them only what was sent; ``meta.vintage`` is the release time that
    the recorded exports list, replayed at its own path, gives August 2026 (conventions §10,
    kind 3)."""
    replay_fixture(EXPORT_RELEASES, "all")
    urls = _ic_export_urls(2021, 9, 60)
    months = _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", *urls)
    for namespace in (None, argparse.Namespace(series_months=60)):
        if namespace is not None:
            tasks.mcp_apply_options(namespace)
        assert tasks.SERIES.value == 60
        result = tasks.get_census_export_series(
            "IC", start_year=2021, start_month=9, end_year=2026, end_month=8
        )
        assert result.meta.vintage == RELEASED_2026_08
        with pytest.raises(InvalidRequestError) as longer:
            tasks.get_census_export_series(
                "IC", start_year=2021, start_month=8, end_year=2026, end_month=8
            )
        assert longer.value.message == (
            "2021-08 to 2026-08 is 61 months; one call fetches at most 60 months. Nothing was "
            "sent. Ask for a shorter range, or for consecutive ranges of at most 60 months one "
            "after another."
        )
    assert sent_urls(months) == urls, "the second series' months are the cache's"


@pytest.mark.usefixtures("restore_series_ceiling")
def test_the_entry_point_applies_series_months_or_exits_with_status_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Core's ``main`` builds the server from ``mcp.build`` and applies the hooks:
    ``--series-months 36`` sets the ceiling before the server runs, on stdio; 61 or 0 ends
    the process with exit status 2 and the refusal on stderr, before anything is served,
    the ceiling unchanged. ``MCPServer.run`` is replaced on the class, since ``main`` builds
    the server that it runs, so nothing is served."""
    from mcp.server.mcpserver import MCPServer

    from xippios.usda.gats.mcp import build

    served: list[dict[str, object]] = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: served.append(kwargs))
    main(build, argv=["--series-months", "36"])
    assert served == [{"transport": "stdio"}]
    assert tasks.SERIES.value == 36
    for value in ("61", "0"):
        with pytest.raises(SystemExit) as exit_info:
            main(build, argv=["--series-months", value])
        assert exit_info.value.code == 2
        assert capsys.readouterr().err.endswith(f"error: {CEILING_REFUSAL.format(int(value))}\n")
    assert served == [{"transport": "stdio"}], "nothing served after a refusal"
    assert tasks.SERIES.value == 36
    monkeypatch.setattr(sys, "argv", ["xippios-usda-gats-mcp", "--series-months", "24"])
    run()
    assert tasks.SERIES.value == 24, "the entry point's run applies the option too"


def test_the_package_contract_for_a_host() -> None:
    """``mcp.build()`` is the tool set a host serves as the entry point does: the caps, the
    server's text from ``tasks.MCP_INSTRUCTIONS`` and the ``--series-months`` hooks
    (conventions §8; sdk-core ADR-0063, decision 7)."""
    from xippios.usda.gats import mcp as entry

    tools = entry.build()
    assert dict(tools.caps) == dict(tasks.MCP_CAPS)
    assert tools.instructions == tasks.MCP_INSTRUCTIONS
    assert (tools.add_options, tools.apply_options) == (
        tasks.mcp_add_options,
        tasks.mcp_apply_options,
    )
    assert tools.option_defaults().series_months == tasks.SERIES.mcp == 24


@pytest.mark.usefixtures("restore_series_ceiling")
def test_a_host_applies_the_options_as_the_entry_point_does() -> None:
    """A host applies the tool set's hooks with their defaults, so a series spans 24 months
    at most there, as on ``xippios-usda-gats-mcp`` without ``--series-months``; until it
    applies them, the Python API's 60 stand."""
    from xippios.usda.gats import mcp as entry

    tools = entry.build()
    assert tasks.SERIES.value == tasks.SERIES.most == 60
    assert tools.apply_options is not None
    tools.apply_options(tools.option_defaults())
    assert tasks.SERIES.value == tasks.SERIES.mcp == 24


UN_EXPORTS = "get_un_trade_exports"
UN_IMPORTS = "get_un_trade_imports"
UN_RE_EXPORTS = "get_un_trade_re_exports"
UN_EXPORT_RELEASES = "get_un_trade_export_data_release_info"
UN_IMPORT_RELEASES = "get_un_trade_import_data_release_info"
UN_EXPORT_RELEASES_URL = f"{BASE_URL}/api/gats/UNTrade/data/exports/dataReleaseDates"
UN_IMPORT_RELEASES_URL = f"{BASE_URL}/api/gats/UNTrade/data/imports/dataReleaseDates"
IC_UN_EXPORTS_URL = f"{BASE_URL}/api/gats/UNTradeExports/reporterCode/IC/year/2019"
TP_UN_IMPORTS_URL = f"{BASE_URL}/api/gats/UNTradeImports/reporterCode/TP/year/2019"
MC_UN_RE_EXPORTS_URL = f"{BASE_URL}/api/gats/UNTradeReExports/reporterCode/MC/year/2019"
UN_DATA_NOTE = (
    "filter by partner_country_code, e.g. 'US' (United States), or by hs6_code, a full code "
    "or a prefix such as the chapter '03', to see the rest"
)
UN_RELEASE_DATES_NOTE = (
    "the list runs newest year first, one row per reporter and year; filter by "
    "reporter_code, e.g. 'IC' (Iceland), or by statistical_year, e.g. 2019, to see the rest"
)
IC_2019_EXPORTS_RELEASED = "2020-06-03T05:50:46"
"""``releaseTimeStamp`` of Iceland's 2019 in the recorded UN exports list, as upstream wrote it."""
UN_TASKS: list[Callable[..., Any]] = [
    tasks.get_un_exports,
    tasks.get_un_imports,
    tasks.get_un_reexports,
]


def _un_release_time(endpoint: str, reporter_code: str, year: str) -> object:
    """The reporter-year's ``releaseTimeStamp`` in a recorded UN list, the text upstream sent."""
    (record,) = [
        r
        for r in _recorded(endpoint, "all")
        if (r["reporterCode"], r["statisticalYear"]) == (reporter_code, year)
    ]
    return record["releaseTimeStamp"]


def _partners_and_codes(records: list[Any]) -> list[tuple[str, str]]:
    return [(r.partner_country_code, r.hs6_code) for r in records]


@pytest.mark.parametrize(
    ("task", "endpoint", "fixture", "case", "release_list", "release_url", "url", "count", "first"),
    [
        (
            tasks.get_un_exports,
            "GATSData_GetUNTradeExports",
            UN_EXPORTS,
            "IC_2019",
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            IC_UN_EXPORTS_URL,
            3980,
            ("15", "070700", Decimal("73524.0"), Decimal("29051.0")),
        ),
        (
            tasks.get_un_imports,
            "GATSData_GetUNTradeImports",
            UN_IMPORTS,
            "TP_2019",
            UN_IMPORT_RELEASES,
            UN_IMPORT_RELEASES_URL,
            TP_UN_IMPORTS_URL,
            2377,
            ("15", "100630", Decimal("31.0"), Decimal("15.0")),
        ),
        (
            tasks.get_un_reexports,
            "GATSData_GetUNTradeReExports",
            UN_RE_EXPORTS,
            "MC_2019",
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            MC_UN_RE_EXPORTS_URL,
            421,
            ("AS", "220421", Decimal("114863.0"), Decimal("0.0")),
        ),
    ],
    ids=["exports_IC", "imports_TP", "re_exports_MC"],
)
def test_un_data_tasks(
    replay_fixture: ReplayFixture,
    task: Callable[..., Any],
    endpoint: str,
    fixture: str,
    case: str,
    release_list: str,
    release_url: str,
    url: str,
    count: int,
    first: tuple[str, str, Decimal, Decimal],
) -> None:
    """One reporter-year across every partner and HS6 code, whole and in upstream order.
    Only the right release list is mounted: the imports list for imports, the exports list
    for exports and, by assumption, re-exports; a request for the other would fail."""
    reporter_code = case[:2]
    releases = replay_fixture(release_list, "all")
    data = replay_fixture(fixture, case)
    result = task(reporter_code, 2019)
    assert len(result.data) == count
    head = result.data[0]
    assert (head.partner_country_code, head.hs6_code, head.value, head.quantity1) == first
    assert isinstance(head.value, Decimal)
    assert _partners_and_codes(result.data) == [
        (r["partnerCountryCode"], r["hS6Code"]) for r in _recorded(fixture, case)
    ], "every record, in upstream order"
    assert {(r.year, r.reporter_country_code) for r in result.data} == {("2019", reporter_code)}
    assert result.meta.source == "usda-gats"
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {
        "reporter_code": reporter_code,
        "year": 2019,
    }
    if task is tasks.get_un_reexports:
        _no_vintage(result.meta)
    else:
        assert result.meta.vintage == _un_release_time(release_list, reporter_code, "2019")
        _published_naive(result.meta)
    assert result.meta.total is None
    assert sent_urls(releases) == [release_url]
    assert sent_urls(data) == [url]


def test_the_un_vintages_are_the_recorded_release_times(replay_fixture: ReplayFixture) -> None:
    """The reporter-years' ``releaseTimeStamp`` texts, from the recorded lists: the exports'
    and the imports' are their tasks' vintage, while Macau's 2019 re-exports, which have no
    list of their own, take neither the exports list's time nor the imports list's."""
    assert _un_release_time(UN_EXPORT_RELEASES, "IC", "2019") == IC_2019_EXPORTS_RELEASED
    assert _un_release_time(UN_IMPORT_RELEASES, "TP", "2019") == "2020-07-16T01:15:37"
    assert _un_release_time(UN_EXPORT_RELEASES, "MC", "2019") == "2020-06-03T05:51:31"
    assert _un_release_time(UN_IMPORT_RELEASES, "MC", "2019") == "2020-06-05T01:25:43"
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_RE_EXPORTS, "MC_2019")
    _no_vintage(tasks.get_un_reexports("MC", 2019).meta)


@pytest.mark.parametrize("endpoint", [UN_EXPORT_RELEASES, UN_IMPORT_RELEASES])
def test_isoformat_gives_back_every_recorded_un_release_time(endpoint: str) -> None:
    """``vintage`` claims upstream's own text for the UN lists too: every record's parsed
    time written back with ``isoformat()`` is the text upstream sent."""
    records = _recorded(endpoint, "all")
    assert len(records) in (3796, 3832)
    for record in records:
        parsed = UNTradeDataReleaseInfo.model_validate(record).release_time_stamp
        assert parsed.tzinfo is None
        assert parsed.isoformat() == record["releaseTimeStamp"]


@pytest.mark.parametrize(
    ("partner_country_code", "hs6_code", "expected"),
    [
        ("US", None, 298),
        ("NO", None, 142),
        (None, "03", 1024),
        (None, "0304", 304),
        (None, "030444", 26),
        ("US", "0304", 16),
        ("US", "030444", 1),
        ("US", "99", 0),
    ],
    ids=[
        "partner",
        "discontinued_partner",
        "chapter",
        "heading",
        "full_code",
        "partner_and_heading",
        "partner_and_code",
        "no_match",
    ],
)
def test_partner_country_code_and_hs6_code_select_after_the_one_request(
    replay_fixture: ReplayFixture,
    partner_country_code: str | None,
    hs6_code: str | None,
    expected: int,
) -> None:
    """Iceland's 2019 exports: ``partner_country_code``, named after the field it reads,
    keeps one partner, ``hs6_code`` the codes it starts (a chapter, a heading, a full code);
    neither is sent upstream. ``NO`` (Norway) was discontinued in 198712 by the countries
    list and is a partner of 2019 here."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    data = replay_fixture(UN_EXPORTS, "IC_2019")
    result = tasks.get_un_exports(
        "IC", 2019, partner_country_code=partner_country_code, hs6_code=hs6_code
    )
    recorded = [
        r
        for r in _recorded(UN_EXPORTS, "IC_2019")
        if (partner_country_code is None or r["partnerCountryCode"] == partner_country_code)
        and (hs6_code is None or str(r["hS6Code"]).startswith(hs6_code))
    ]
    assert len(result.data) == len(recorded) == expected
    assert _partners_and_codes(result.data) == [
        (r["partnerCountryCode"], r["hS6Code"]) for r in recorded
    ]
    request = result.meta.request
    assert (request.get("partner_country_code"), request.get("hs6_code")) == (
        partner_country_code,
        hs6_code,
    ), "a filter not given is left out (sdk-core ADR-0041, decision 3)"
    assert result.meta.vintage == IC_2019_EXPORTS_RELEASED
    assert sent_urls(data) == [IC_UN_EXPORTS_URL], "the filters are not sent upstream"


def test_the_un_release_list_is_fetched_once_for_two_task_calls(
    replay_fixture: ReplayFixture,
) -> None:
    """The client caches the UN lists, for a day: the second call sends only its data
    request, and the re-exports task reads the exports list from the same entry."""
    releases = replay_fixture(UN_EXPORT_RELEASES, "all")
    exports = replay_fixture(UN_EXPORTS, "IC_2019")
    re_exports = replay_fixture(UN_RE_EXPORTS, "MC_2019")
    tasks.get_un_exports("IC", 2019)
    tasks.get_un_exports("IC", 2019, hs6_code="03")
    tasks.get_un_reexports("MC", 2019)
    assert releases.call_count == 1
    assert sent_urls(exports) == [IC_UN_EXPORTS_URL], "the reporter-year is cached for a day"
    assert sent_urls(re_exports) == [MC_UN_RE_EXPORTS_URL]


def test_a_listed_reporter_year_without_re_exports_is_an_empty_result(
    replay_fixture: ReplayFixture,
) -> None:
    """Recorded: Iceland's 2019 re-exports answer 200 with ``[]``. The exports list has
    Iceland's 2019 and the code is listed, so empty means empty, and the exports' release
    time is no vintage of the re-exports."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    data = replay_fixture(UN_RE_EXPORTS, "IC_2019")
    result = tasks.get_un_reexports("IC", 2019)
    assert result.data == []
    _no_vintage(result.meta)
    assert result.meta.endpoint == "GATSData_GetUNTradeReExports"
    assert sent_urls(data) == [f"{BASE_URL}/api/gats/UNTradeReExports/reporterCode/IC/year/2019"]


def test_a_reporter_year_the_list_lacks_is_not_found(replay_fixture: ReplayFixture) -> None:
    """GATS answers Iceland's 2020 with 200 ``[]`` (``unreleased_year.json``); the exports
    list holds Iceland's 1989 to 2019 and no year after 2019 for anyone, so the task refuses
    it without the data request, naming both."""
    releases = replay_fixture(UN_EXPORT_RELEASES, "all")
    data = replay_fixture(UN_EXPORTS, "unreleased_year")
    with pytest.raises(NotFoundError) as info:
        tasks.get_un_exports("IC", 2020)
    message = info.value.message
    assert message.startswith(
        "GATS has no UN Trade exports for reporter IC in 2020: "
        "GATSData_GetUNTradeExportDataReleaseInfo lists 31 years of exports for reporter IC, "
        "1989 to 2019; the latest year it lists for any reporter is 2019, and its newest "
        "release time is 2021-01-18T01:25:58. GATS answers a reporter-year it has not "
        f"released with an empty list, so the package checks the release list first. {READ} "
        "It was fetched at "
    ), "a year after the latest the list holds: refused, saying what was sent (way P2)"
    assert "api.fas.usda.gov" not in message
    assert (releases.call_count, data.call_count) == (1, 0)


def test_a_reporter_year_the_list_lacks_before_its_latest_is_the_empty_list_with_a_note(
    replay_fixture: ReplayFixture,
) -> None:
    """Macau's exports skip 2000 to 2014, 2017 and 2018, and the list's latest year is 2019,
    so Macau's 2017 is a period GATS holds no data for: the task answers the empty list with
    a note naming the reporter's listed years and the list's latest, and sends no data
    request, as the maintainer decided for the sources behind the gateway
    (https://github.com/xippios/sdk-usda-esr/issues/88#issuecomment-7193147010). A year after
    the latest, 2035, is still refused, the release list read and no data requested."""
    releases = replay_fixture(UN_EXPORT_RELEASES, "all")
    future = replay_fixture(UN_EXPORTS, "future_year")
    gap = tasks.get_un_exports("MC", 2017)
    assert gap.data == []
    assert gap.meta.notes == [
        "GATS holds no UN Trade exports for reporter MC in 2017: "
        "GATSData_GetUNTradeExportDataReleaseInfo lists 12 years of exports for reporter MC, "
        "1991 to 1999, 2015, 2016, 2019; the latest year it lists for any reporter is 2019, and "
        f"its newest release time is 2021-01-18T01:25:58. {READ}"
    ]
    assert gap.meta.request == {"reporter_code": "MC", "year": 2017}
    assert (gap.meta.vintage, gap.meta.published_at) == (None, None)
    entry = cache.get(cache_key("GET", httpx.URL(UN_EXPORT_RELEASES_URL)))
    assert entry is not None
    assert gap.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)
    with pytest.raises(NotFoundError, match="UN Trade exports for reporter IC in 2035") as later:
        tasks.get_un_exports("IC", 2035)
    assert f"{READ} It was fetched at " in later.value.message
    assert future.call_count == 0, "GATS's 200 [] for 2035 is never asked for"
    assert sent_urls(releases) == [UN_EXPORT_RELEASES_URL]


def test_the_re_exports_refuse_a_reporter_year_the_exports_list_lacks(
    replay_fixture: ReplayFixture,
) -> None:
    """Chad (``CD``) is only in the imports list: the re-exports read the exports list,
    another flow's, so they keep refusing a reporter-year it lacks, the refusal naming the
    list read and the assumption, and saying when it was fetched."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    with pytest.raises(NotFoundError) as none:
        tasks.get_un_reexports("CD", 2019)
    message = none.value.message
    assert message.startswith(
        "GATS has no UN Trade re-exports for reporter CD in 2019: "
        "GATSData_GetUNTradeExportDataReleaseInfo lists no year of exports for reporter CD; "
        "the latest year it lists for any reporter is 2019"
    )
    assert (
        "GATS publishes no UN Trade release list for re-exports: the package read the exports "
        f"list and assumes that it holds for re-exports. {READ} It was fetched at "
    ) in message, "the list read and the assumption"
    assert " UTC and is kept for a day" in message, "the UN lists' cache, the feed frozen"


def test_an_imports_reporter_year_is_checked_against_the_imports_list(
    replay_fixture: ReplayFixture,
) -> None:
    """Haiti (``HA``) is in the exports list only, and Chad (``CD``) lists one year of
    imports, 1995: both answer 2019 with the empty list and a note on the imports list."""
    replay_fixture(UN_IMPORT_RELEASES, "all")
    haiti = tasks.get_un_imports("HA", 2019)
    assert haiti.data == []
    (note,) = haiti.meta.notes
    assert note.startswith(
        "GATS holds no UN Trade imports for reporter HA in 2019: "
        "GATSData_GetUNTradeImportDataReleaseInfo lists no year of imports for reporter HA;"
    )
    assert "publishes no" not in note
    (chad,) = tasks.get_un_imports("CD", 2019).meta.notes
    assert "lists 1 year of imports for reporter CD, 1995;" in chad


def test_a_discontinued_code_is_accepted_on_the_un_side(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The countries list marks ``AS`` (Australia) and ``DA`` (Denmark) discontinued in
    198712; the Census tasks answer ``DA``, a leaf, for 2019 with the empty list and a note,
    and accept ``AS``, a parent; the UN Trade data keeps both. As a partner ``AS`` selects
    Macau's 27 re-export records of 2019 (recorded); as a reporter it passes the check and
    meets the release list, which lists its imports to 2018 and its exports to 2016. NOT
    RECORDED: no answer for Australia's 2018 imports is recorded, so the data route answers
    GATS's recorded empty answer, ``[]``, and the test asserts of that reporter-year only what
    was sent, with the release time that the recorded imports list gives (conventions §10,
    kind 3)."""
    denmark = tasks.get_census_exports("DA", 2019, 1)
    assert denmark.data == []
    assert denmark.meta.notes[0].startswith("partner_code 'DA' (Denmark) was discontinued")
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_RE_EXPORTS, "MC_2019")
    australia = tasks.get_un_reexports("MC", 2019, partner_country_code="AS")
    assert len(australia.data) == 27
    assert {r.partner_country_code for r in australia.data} == {"AS"}
    assert australia.data[0].hs6_code == "220421"
    releases = replay_fixture(UN_IMPORT_RELEASES, "all")
    url = f"{BASE_URL}/api/gats/UNTradeImports/reporterCode/AS/year/2018"
    data = respx_mock.get(url).mock(return_value=httpx.Response(200, json=[]))
    reported = tasks.get_un_imports("AS", 2018)
    assert reported.meta.vintage == _un_release_time(UN_IMPORT_RELEASES, "AS", "2018")
    assert reported.meta.vintage == "2020-06-04T13:12:54"
    assert sent_urls(releases) == [UN_IMPORT_RELEASES_URL]
    assert sent_urls(data) == [url]
    (exports,) = tasks.get_un_exports("AS", 2019).meta.notes
    assert "lists 28 years of exports for reporter AS, 1989 to" in exports


def test_un_arguments_are_checked_before_any_request(respx_mock: respx.MockRouter) -> None:
    """respx is active with no routes mounted, so any upstream call would fail loudly."""
    for task in UN_TASKS:
        with pytest.raises(InvalidRequestError, match="reporter_code must be a two-character"):
            task(1, 2019)
        with pytest.raises(UnknownCode, match=r"Did you mean IC \(Iceland\)") as reporter:
            task("ISL", 2019)
        assert "GATS answers an unknown reporter code with an empty result" in (
            reporter.value.message
        )
        with pytest.raises(UnknownCode, match="'CHN' is not a partner_country_code") as partner:
            task("IC", 2019, partner_country_code="CHN")
        assert "The UN Trade operations take no partner" in partner.value.message
        with pytest.raises(InvalidRequestError, match="four-digit year such as 2026, got 19"):
            task("IC", 19)
        with pytest.raises(InvalidRequestError, match="four-digit year such as 2026, got '2019'"):
            task("IC", "2019")
        with pytest.raises(InvalidRequestError, match="hs6_code must be 1 to 6 digits") as seven:
            task("IC", 2019, hs6_code="0304441")
        assert not isinstance(seven.value, UnknownCode)
    with pytest.raises(InvalidRequestError, match='product_type must be "X" \\(exports\\)'):
        tasks.get_un_release_dates("R")  # type: ignore[arg-type]
    with pytest.raises(InvalidRequestError, match="reporter_code must be a two-character"):
        tasks.get_un_release_dates(ProductType.X, reporter_code=1)  # type: ignore[arg-type]
    with pytest.raises(InvalidRequestError, match=r"^statistical_year must be a four-digit year"):
        tasks.get_un_release_dates(ProductType.M, statistical_year=19)
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize(
    ("task", "arguments", "filters", "release_list", "url", "param", "first"),
    [
        (
            tasks.get_un_exports,
            ("AUS", 2019),
            {},
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            "reporter_code",
            [("AS", "Australia"), ("A2", "Australia")],
        ),
        (
            tasks.get_un_imports,
            ("NOR", 2019),
            {},
            UN_IMPORT_RELEASES,
            UN_IMPORT_RELEASES_URL,
            "reporter_code",
            [("NO", "Norway"), ("N3", "Norway")],
        ),
        (
            tasks.get_un_reexports,
            ("MC", 2019),
            {"partner_country_code": "AUS"},
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            "partner_country_code",
            [("AS", "Australia"), ("A2", "Australia")],
        ),
        (
            tasks.get_un_exports,
            ("FRA", 2019),
            {},
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            "reporter_code",
            [("F1", "France"), ("FR", "France")],
        ),
    ],
    ids=["exports_AUS", "imports_NOR", "re_exports_partner_AUS", "exports_FRA"],
)
def test_a_shared_iso_code_is_refused_with_the_listed_reporters_first(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: Callable[..., Any],
    arguments: tuple[Any, ...],
    filters: dict[str, Any],
    release_list: str,
    url: str,
    param: str,
    first: list[tuple[str, str]],
) -> None:
    """An ISO code two listed codes share leads to both; a UN task reads the flow's
    release list, which it reads before its data anyway, and names the code the list
    holds as a reporter first, still before the data call: ``AUS`` names ``AS``, the code
    the UN data uses, before ``A2``, the current code that leads without the list, and
    ``FRA`` keeps ``F1`` first, since there the list holds the child, not the parent."""
    releases = replay_fixture(release_list, "all")
    with pytest.raises(UnknownCode) as info:
        task(*arguments, **filters)
    assert info.value.param == param
    names = ", ".join(f"{code} ({name})" for code, name in first)
    assert f"Did you mean {names}?" in info.value.message
    assert "Nothing was sent." not in info.value.message, "the release list was read"
    assert " release list (GATSData_GetUNTrade" in info.value.message
    assert "was read to rank the codes, and nothing else was sent." in info.value.message
    assert sent_urls(releases) == [url], "the release list, then no data call"
    assert respx_mock.calls.call_count == 1


def test_un_release_dates_rank_a_shared_iso_code_and_the_census_tasks_do_not(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """``get_un_release_dates`` ranks a refused reporter by the list it answers from; the
    Census tasks keep the countries list's order, the current ``A2`` first, and send
    nothing; a refusal without a shared code, ``ISL``, reads no list either."""
    releases = replay_fixture(UN_EXPORT_RELEASES, "all")
    with pytest.raises(UnknownCode) as un:
        tasks.get_un_release_dates(ProductType.X, reporter_code="AUS")
    assert "Did you mean AS (Australia), A2 (Australia)?" in un.value.message
    assert sent_urls(releases) == [UN_EXPORT_RELEASES_URL]
    with pytest.raises(UnknownCode) as census:
        tasks.get_census_exports("AUS", 2026, 8)
    assert "Did you mean A2 (Australia), AS (Australia)?" in census.value.message
    with pytest.raises(UnknownCode, match=r"Did you mean IC \(Iceland\)"):
        tasks.get_un_imports("ISL", 2019)
    with pytest.raises(InvalidRequestError, match="four-digit year such as 2026, got 19"):
        tasks.get_un_exports("IC", 19, partner_country_code="AUS")
    assert respx_mock.calls.call_count == 1, "only the UN exports list, once"


def test_a_shared_iso_code_is_refused_unranked_when_the_list_cannot_be_read(
    respx_mock: respx.MockRouter,
    over_rate_limit: httpx.Response,
) -> None:
    """NOT RECORDED here (conventions §10, kind 3): psd's recorded 429, its body and three
    quota headers, served in memory on the UN exports list behind the same gateway, which
    answers a spent quota alike on every path behind it. The list only ranks the refusal, so
    a failed read gives way to the refusal the first check made: ``UnknownCode`` naming the
    countries list's order, the current ``A2`` first, never the list's ``RateLimitError``;
    nothing goes to the data path."""
    releases = respx_mock.get(UN_EXPORT_RELEASES_URL).mock(return_value=over_rate_limit)
    data = respx_mock.get(f"{BASE_URL}/api/gats/UNTradeExports/reporterCode/AUS/year/2019")
    with pytest.raises(UnknownCode) as info:
        tasks.get_un_exports("AUS", 2019)
    assert type(info.value) is UnknownCode
    assert info.value.param == "reporter_code"
    assert "Did you mean A2 (Australia), AS (Australia)?" in info.value.message
    assert "Nothing was sent." not in info.value.message, "the release list was asked for"
    assert (
        "The UN Trade exports release list (GATSData_GetUNTradeExportDataReleaseInfo) was "
        "asked for to rank the codes and could not be read (RateLimitError), and nothing "
        "else was sent."
    ) in info.value.message
    assert info.value.__cause__ is None
    assert releases.call_count == 1, "the list was asked once, not retried"
    assert data.call_count == 0
    assert respx_mock.calls.call_count == 1


@pytest.mark.anyio
async def test_a_shared_iso_code_over_mcp_names_the_reporting_code_first(
    replay_fixture: ReplayFixture,
) -> None:
    """End to end: the tool's error names ``AS`` before ``A2`` for ``AUS``."""
    releases = replay_fixture(UN_EXPORT_RELEASES, "all")
    data = replay_fixture(UN_EXPORTS, "IC_2019")
    with pytest.raises(
        AssertionError,
        match=r"error: UnknownCode: 'AUS' is not a reporter_code .* Did you mean AS "
        r"\(Australia\), A2 \(Australia\)",
    ):
        await mcp_call(server, "usda_gats_get_un_exports", {"reporter_code": "AUS", "year": 2019})
    assert sent_urls(releases) == [UN_EXPORT_RELEASES_URL]
    assert data.call_count == 0


@pytest.mark.parametrize(
    ("product_type", "endpoint", "fixture", "url", "count", "reporters", "first"),
    [
        (
            ProductType.X,
            "GATSData_GetUNTradeExportDataReleaseInfo",
            UN_EXPORT_RELEASES,
            UN_EXPORT_RELEASES_URL,
            3796,
            206,
            ("2019", "AC", datetime(2020, 10, 11, 1, 15, 48)),
        ),
        (
            ProductType.M,
            "GATSData_GetUNTradeImportDataReleaseInfo",
            UN_IMPORT_RELEASES,
            UN_IMPORT_RELEASES_URL,
            3832,
            207,
            ("2019", "AC", datetime(2020, 10, 11, 1, 15, 44)),
        ),
    ],
    ids=["X", "M"],
)
def test_get_un_release_dates(
    replay_fixture: ReplayFixture,
    product_type: ProductType,
    endpoint: str,
    fixture: str,
    url: str,
    count: int,
    reporters: int,
    first: tuple[str, str, datetime],
) -> None:
    """The whole list from the wire, then from the cache with the entry's stored time as
    ``retrieved_at`` (conventions §4), proved by the route's call count."""
    route = replay_fixture(fixture, "all")
    result = tasks.get_un_release_dates(product_type)
    assert len(result.data) == count
    head = result.data[0]
    assert (head.statistical_year, head.reporter_code, head.release_time_stamp) == first
    assert {r.product_type for r in result.data} == {product_type}
    assert len({r.reporter_code for r in result.data}) == reporters
    assert {r.statistical_year for r in result.data} == {str(y) for y in range(1989, 2020)}
    assert max(r.release_time_stamp for r in result.data).date().isoformat() == "2021-01-18"
    assert result.meta.endpoint == endpoint
    assert result.meta.request == {
        "product_type": product_type.value,
    }
    assert (result.meta.published_at, result.meta.vintage) == (None, None)
    assert result.meta.retrieved_at.tzinfo is not None
    entry = cache.get(cache_key("GET", httpx.URL(url)))
    assert entry is not None
    again = tasks.get_un_release_dates(product_type, statistical_year=2019)
    assert route.call_count == 1
    assert again.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)
    assert len(again.data) == 32
    assert sent_urls(route) == [url]


def test_un_release_dates_filter_by_reporter_and_year(replay_fixture: ReplayFixture) -> None:
    """``reporter_code`` keeps one reporter's years, newest first, ``statistical_year`` one year's
    reporters in code order; a listed reporter and a year it lacks selects nothing."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_IMPORT_RELEASES, "all")
    iceland = tasks.get_un_release_dates(ProductType.X, reporter_code="IC")
    assert [r.statistical_year for r in iceland.data] == [str(y) for y in range(2019, 1988, -1)]
    assert {r.reporter_code for r in iceland.data} == {"IC"}
    assert iceland.data[0].release_time_stamp.isoformat() == IC_2019_EXPORTS_RELEASED
    assert iceland.meta.request == {"product_type": "X", "reporter_code": "IC"}
    latest = tasks.get_un_release_dates(ProductType.M, statistical_year=2019)
    codes = [r.reporter_code for r in latest.data]
    assert len(codes) == 32
    assert codes == sorted(codes)
    assert "TP" in codes
    assert latest.meta.request == {"product_type": "M", "statistical_year": 2019}
    (one,) = tasks.get_un_release_dates("M", reporter_code="TP", statistical_year=2019).data  # type: ignore[arg-type]
    assert one.release_time_stamp.isoformat() == "2020-07-16T01:15:37"
    assert (
        tasks.get_un_release_dates(ProductType.X, reporter_code="AS", statistical_year=2018).data
        == []
    )
    assert (
        len(
            tasks.get_un_release_dates(
                ProductType.M, reporter_code="AS", statistical_year=2018
            ).data
        )
        == 1
    )
    assert tasks.get_un_release_dates(ProductType.X, reporter_code="CD").data == []


def test_the_un_release_lists_keep_their_vintage_empty_and_take_no_since(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The UN Trade feed is frozen, and a frozen feed's list of release dates is no single
    release, so ``get_un_release_dates`` keeps ``meta.vintage`` and ``meta.published_at``
    empty, whole, filtered and empty alike, and takes no ``since``, the name of a vintage
    taken back, where the Census list carries its newest release (conventions §4; sdk-core
    ADR-0041, decision 10; ADR-0061, decision 4). The behavior stood before the Census list
    took ``since``, so the test passes at its own commit."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_IMPORT_RELEASES, "all")
    for result in (
        tasks.get_un_release_dates(ProductType.X),
        tasks.get_un_release_dates(ProductType.M),
        tasks.get_un_release_dates(ProductType.X, reporter_code="IC"),
        tasks.get_un_release_dates(ProductType.M, statistical_year=2019),
        tasks.get_un_release_dates(ProductType.X, reporter_code="CD"),
    ):
        _no_vintage(result.meta)
    assert "since" not in inspect.signature(tasks.get_un_release_dates_async).parameters
    with pytest.raises(TypeError, match="since"):
        tasks.get_un_release_dates(ProductType.X, since="2021-01-18T00:00:00")  # type: ignore[call-arg]
    assert respx_mock.calls.call_count == 2, "the two lists, once each"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "endpoint", "fixture", "case", "release_list", "count", "narrow", "narrowed"),
    [
        (
            "usda_gats_get_un_exports",
            "GATSData_GetUNTradeExports",
            UN_EXPORTS,
            "IC_2019",
            UN_EXPORT_RELEASES,
            3980,
            {"partner_country_code": "US", "hs6_code": "0304"},
            16,
        ),
        (
            "usda_gats_get_un_imports",
            "GATSData_GetUNTradeImports",
            UN_IMPORTS,
            "TP_2019",
            UN_IMPORT_RELEASES,
            2377,
            {"hs6_code": "1006"},
            20,
        ),
        (
            "usda_gats_get_un_reexports",
            "GATSData_GetUNTradeReExports",
            UN_RE_EXPORTS,
            "MC_2019",
            UN_EXPORT_RELEASES,
            421,
            {"partner_country_code": "AS"},
            27,
        ),
    ],
    ids=["exports", "imports", "re_exports"],
)
async def test_the_un_data_tools_name_both_filters_when_cut(
    replay_fixture: ReplayFixture,
    tool: str,
    endpoint: str,
    fixture: str,
    case: str,
    release_list: str,
    count: int,
    narrow: dict[str, str],
    narrowed: int,
) -> None:
    """Over MCP each reporter-year is cut at the default cap with a note naming
    ``partner_country_code`` and ``hs6_code`` (sdk-core ADR-0038); a filtered call comes back
    whole."""
    replay_fixture(release_list, "all")
    data = replay_fixture(fixture, case)
    url = {
        UN_EXPORTS: IC_UN_EXPORTS_URL,
        UN_IMPORTS: TP_UN_IMPORTS_URL,
        UN_RE_EXPORTS: MC_UN_RE_EXPORTS_URL,
    }[fixture]
    arguments: dict[str, object] = {"reporter_code": case[:2], "year": 2019}
    payload = await mcp_call(server, tool, arguments)
    shown = len(payload["data"])
    assert shown == {UN_EXPORTS: 141, UN_IMPORTS: 70, UN_RE_EXPORTS: 200}[fixture], (
        "the names of the answer's partners and HS6 codes in meta count in the 64 KB"
    )
    assert payload["note"] == (
        f"showing {shown} of {count} rows (cap: 200 rows or 65536 bytes); {UN_DATA_NOTE}"
    )
    first = _recorded(fixture, case)[0]
    assert payload["data"][0] == {
        "year": "2019",
        "reporter_country_code": case[:2],
        "partner_country_code": first["partnerCountryCode"],
        "hs6_code": first["hS6Code"],
        "census_uom_id1": 0,
        "census_uom_id2": 0,
        "fas_converted_uom_id": 47,
        "fas_non_converted_uom_id": first["fasNonConvertedUOMId"],
        "quantity1": first["quantity1"],
        "quantity2": first["quantity2"],
        "value": first["value"],
    }, "Decimal values are JSON numbers (sdk-core ADR-0031)"
    assert _json_number(payload["data"][0]["value"])
    assert payload["meta"]["endpoint"] == endpoint
    if fixture == UN_RE_EXPORTS:
        assert (payload["meta"]["vintage"], payload["meta"]["published_at"]) == (None, None)
    else:
        assert payload["meta"]["vintage"] == _un_release_time(release_list, case[:2], "2019")
        assert payload["meta"]["published_at"] == payload["meta"]["vintage"]
        assert payload["meta"]["published_at_naive"] is True
    whole = await mcp_call(server, tool, {**arguments, **narrow})
    assert len(whole["data"]) == narrowed
    assert "note" not in whole
    assert whole["meta"]["request"] == {"reporter_code": case[:2], "year": 2019, **narrow}
    assert sent_urls(data) == [url], "the filters are not sent upstream, the year cached"
    replay_fixture(COUNTRY_LIST, "all")
    with pytest.raises(AssertionError, match="error: UnknownCode: 'ZZ' is not a reporter_code"):
        await mcp_call(server, tool, {**arguments, "reporter_code": "ZZ"})
    with pytest.raises(AssertionError, match="error: NotFoundError: GATS has no UN Trade"):
        await mcp_call(server, tool, {**arguments, "year": 2020})


@pytest.mark.anyio
async def test_the_un_release_dates_tool_names_its_filters_when_cut(
    replay_fixture: ReplayFixture,
) -> None:
    """3,796 reporter-years over MCP: cut at 200 rows, 2019's 32, 2018's 80 and 88 of
    2017's, with a note naming ``reporter_code`` and ``statistical_year``; one reporter comes back
    whole."""
    route = replay_fixture(UN_EXPORT_RELEASES, "all")
    payload = await mcp_call(server, "usda_gats_get_un_release_dates", {"product_type": "X"})
    assert len(payload["data"]) == 200
    assert payload["data"][0] == {
        "statistical_year": "2019",
        "product_type": "X",
        "reporter_code": "AC",
        "release_time_stamp": "2020-10-11T01:15:48",
    }
    assert payload["data"][-1]["statistical_year"] == "2017"
    assert payload["note"] == (
        f"showing 200 of 3796 rows (cap: 200 rows or 65536 bytes); {UN_RELEASE_DATES_NOTE}; "
        "continue with offset=200"
    )
    after = await mcp_call(
        server, "usda_gats_get_un_release_dates", {"product_type": "X", "offset": 200}
    )
    assert after["note"].startswith("showing rows 201 to 400 of 3796")
    iceland = await mcp_call(
        server, "usda_gats_get_un_release_dates", {"product_type": "X", "reporter_code": "IC"}
    )
    assert len(iceland["data"]) == 31
    assert "note" not in iceland
    assert iceland["meta"]["request"] == {"product_type": "X", "reporter_code": "IC"}
    assert sent_urls(route) == [UN_EXPORT_RELEASES_URL]


def test_the_un_tasks_over_http(replay_fixture: ReplayFixture) -> None:
    """The router serves the UN tasks as GET routes: values are JSON numbers, an unknown
    reporter is a 422 problem, an unlisted reporter-year a 404."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_EXPORTS, "IC_2019")
    app = FastAPI()
    app.include_router(router)
    http = TestClient(app)
    params: dict[str, str | int] = {
        "reporter_code": "IC",
        "year": 2019,
        "partner_country_code": "US",
    }
    response = http.get("/usda-gats/get_un_exports", params={**params, "hs6_code": "030444"})
    assert response.status_code == 200, response.text
    (row,) = response.json()["data"]
    assert (row["hs6_code"], row["value"]) == ("030444", 104692323.0)
    assert response.json()["meta"]["vintage"] == IC_2019_EXPORTS_RELEASED
    replay_fixture(COUNTRY_LIST, "all")
    rejected = http.get("/usda-gats/get_un_exports", params={**params, "reporter_code": "ZZ"})
    assert rejected.status_code == 422
    assert rejected.json()["title"] == "UnknownCode"
    unlisted = http.get("/usda-gats/get_un_exports", params={**params, "year": 2020})
    assert unlisted.status_code == 404
    assert unlisted.json()["title"] == "NotFoundError"
    releases = http.get(
        "/usda-gats/get_un_release_dates", params={"product_type": "X", "statistical_year": 2019}
    )
    assert releases.status_code == 200
    assert len(releases.json()["data"]) == 32


TASK_REFUSALS: list[tuple[Callable[[], object], str]] = [
    (lambda: tasks.get_census_release_dates("Z"), 'product_type must be "X"'),  # type: ignore[arg-type]
    (
        lambda: tasks.get_census_export_series(
            "IC", start_year=2026, start_month=8, end_year=2026, end_month=7
        ),
        "the range starts at 2026-08, after its end 2026-07",
    ),
    (lambda: tasks.list_countries(search=3), "search must be text"),  # type: ignore[arg-type]
]
"""The refusals that ``tasks`` makes itself before any request, each with its opening."""


@pytest.mark.parametrize(("refuse", "opening"), TASK_REFUSALS)
def test_a_task_refusal_before_a_request_says_that_nothing_was_sent(
    respx_mock: respx.MockRouter, refuse: Callable[[], object], opening: str
) -> None:
    """A task's own refusal of an argument comes before any request (respx is active with
    no route mounted), so it says so after its first sentence (conventions §5)."""
    with pytest.raises(InvalidRequestError) as info:
        refuse()
    message = info.value.message
    assert message.startswith(opening)
    assert message.split(". ", 1)[1].startswith("Nothing was sent."), message
    assert not respx_mock.calls


def test_a_census_answer_names_its_partner_its_rows_codes_and_their_units(
    replay_fixture: ReplayFixture,
) -> None:
    """Each code field of a record declares the packaged list that names it (``NamedBy``),
    so the answer names the partner of its rows and their four unit ids, and the task names
    the partner it was asked for (``names_codes``; sdk-core ADR-0067)."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "CH_2026_8")
    names = tasks.get_census_exports("CH", 2026, 8).meta.names
    assert names["partner_code"] == {"CH": "China"}
    assert names["country_code"] == {"CH": "China"}
    assert names["census_uom_id1"]["47"] == "Kilograms"
    assert {"census_uom_id2", "fas_converted_uom_id", "fas_non_converted_uom_id"} <= set(names)


def test_an_answer_without_rows_names_what_the_call_asked_for(
    replay_fixture: ReplayFixture,
) -> None:
    """A listed partner without trade answers no row, and its answer still names the partner
    asked for; the district tasks name the district asked for, and the UN Trade tasks the
    reporter (sdk-core ADR-0067, decision 3)."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "no_data_valid_partner")
    empty = tasks.get_census_exports("BV", 2026, 8)
    assert empty.data == []
    assert empty.meta.names == {"partner_code": {"BV": "Bouvet Island"}}
    replay_fixture(DISTRICT_EXPORTS, "IC_2026_8")
    district = tasks.get_customs_district_exports("IC", 2026, 8, customs_district_id=10)
    assert district.meta.names["customs_district_id"] == {"10": "NEW YORK, N.Y."}
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_RE_EXPORTS, "IC_2019")
    un = tasks.get_un_reexports("IC", 2019)
    assert un.data == []
    assert un.meta.names == {"reporter_code": {"IC": "Iceland"}}


def test_a_un_answer_names_its_countries_its_hs6_codes_and_its_units(
    replay_fixture: ReplayFixture,
) -> None:
    """A UN Trade record names its reporter, its partner, its HS6 code and its four unit
    ids from the packaged lists, and a full ``hs6_code`` asked for is named too."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    replay_fixture(UN_EXPORTS, "IC_2019")
    result = tasks.get_un_exports("IC", 2019, hs6_code="030444")
    names = result.meta.names
    assert names["reporter_code"] == names["reporter_country_code"] == {"IC": "Iceland"}
    assert names["hs6_code"] == {"030444": "Codlet Fillets Frh/Ch"}
    assert set(names["partner_country_code"]) == {r.partner_country_code for r in result.data}
    assert {"census_uom_id1", "census_uom_id2", "fas_converted_uom_id"} <= set(names)
    assert "fas_non_converted_uom_id" in names
    partner = tasks.get_un_exports("IC", 2019, partner_country_code="US")
    assert partner.meta.names["partner_country_code"] == {"US": "United States"}, (
        "the filter, named after the records' field, names its code under it"
    )
    chapter = tasks.get_un_exports("IC", 2019, hs6_code="03")
    assert set(chapter.meta.names["hs6_code"]) == {r.hs6_code for r in chapter.data}, (
        "a prefix names no code of its own: the rows' codes alone"
    )


def test_a_country_names_its_region_and_its_parent(respx_mock: respx.MockRouter) -> None:
    """``list_countries`` names each record's region and parent code from the packaged
    regions and countries lists, and a customs district its region by the name upstream
    sends beside it, which ``meta.names`` takes nothing for."""
    result = tasks.list_countries(search="CHN")
    assert result.meta.names["region_code"] == {"R40": "East Asia"}
    assert result.meta.names["country_parent_code"] == {"CH": "China"}
    districts = tasks.list_customs_districts()
    assert "customs_district_region_code" not in districts.meta.names
    assert not respx_mock.calls


@pytest.mark.parametrize(
    ("code", "name"), [("CN", "Comoros"), ("GB", "Gabon"), ("UK", "United Kingdom")]
)
def test_an_answer_names_the_country_its_code_stands_for(
    replay_fixture: ReplayFixture, respx_mock: respx.MockRouter, code: str, name: str
) -> None:
    """GATS's ``CN`` is Comoros and ``GB`` Gabon, not China and the United Kingdom, which are
    ``CH`` and ``UK``: the answer names the country the code stands for, so a caller sees it.
    NOT RECORDED for these partners: each month is served the recorded empty answer of a
    listed partner without trade, Bouvet Island (``BV``) in August 2026, and the test asserts
    only the names of the code that the call sent (conventions §10, kind 3)."""
    replay_fixture(EXPORT_RELEASES, "all")
    url = f"{BASE_URL}/api/gats/censusExports/partnerCode/{code}/year/2026/month/8"
    _answer_months(respx_mock, EXPORTS, "no_data_valid_partner", url)
    names = tasks.get_census_exports(code, 2026, 8).meta.names
    assert names["partner_code"] == {code: name}


@pytest.mark.anyio
async def test_an_async_answer_without_rows_names_what_the_call_asked_for(
    replay_fixture: ReplayFixture,
) -> None:
    """The ``async def`` of a task names the codes a call asks for as its sync facade does,
    since ``names_codes`` decorates the ``async def`` itself (sdk-core ADR-0067, decision 3):
    a Python caller that awaits it gets the partner of an answer without rows too."""
    replay_fixture(EXPORT_RELEASES, "all")
    replay_fixture(EXPORTS, "no_data_valid_partner")
    empty = await tasks.get_census_exports_async("BV", 2026, 8)
    assert empty.data == []
    assert empty.meta.names == {"partner_code": {"BV": "Bouvet Island"}}


# a code that the packaged lists lack is looked up at GATS (conventions §5; sdk-core ADR-0074)

NEWER_COUNTRY, NEWER_DISTRICT, NEWER_HS6 = "Q9", 62, "020140"
"""The codes that ``newer_lists`` of ``conftest.py`` adds to GATS's lists, which the packaged
lists lack."""
NEWER: dict[str, tuple[object, str]] = {
    "partner_code": (NEWER_COUNTRY, "Country Added Since"),
    "customs_district_id": (NEWER_DISTRICT, "DISTRICT ADDED SINCE"),
    "reporter_code": (NEWER_COUNTRY, "Country Added Since"),
    "partner_country_code": (NEWER_COUNTRY, "Country Added Since"),
    "hs6_code": (NEWER_HS6, "Code Added Since"),
}
"""Each argument that takes a code, with the newer code given for it and its name."""
LACKING: dict[str, object] = {
    "partner_code": "q9",
    "customs_district_id": 63,
    "reporter_code": "q9",
    "partner_country_code": "q9",
    "hs6_code": "020141",
}
"""A code for each argument that neither the packaged list nor ``newer_lists`` holds, the newer
code the closest of GATS's own list."""
LISTS = {
    "partner_code": COUNTRY_LIST_URL,
    "customs_district_id": DISTRICT_LIST_URL,
    "reporter_code": COUNTRY_LIST_URL,
    "partner_country_code": COUNTRY_LIST_URL,
    "hs6_code": HS6_LIST_URL,
}
"""The list of GATS's own in which each argument's code is looked up."""
LIST_NAMES = {
    COUNTRY_LIST_URL: "countries",
    DISTRICT_LIST_URL: "customsDistricts",
    HS6_LIST_URL: "HS6Commodities",
}
_PARTNER, _DISTRICT = ("partner_code",), ("partner_code", "customs_district_id")
_REPORTER = ("reporter_code", "partner_country_code", "hs6_code")
CODED: dict[str, tuple[str, tuple[str, ...]]] = {
    "get_census_exports": (EXPORT_RELEASES, _PARTNER),
    "get_census_imports": (IMPORT_RELEASES, _PARTNER),
    "get_census_reexports": (EXPORT_RELEASES, _PARTNER),
    "get_census_export_series": (EXPORT_RELEASES, _PARTNER),
    "get_census_import_series": (IMPORT_RELEASES, _PARTNER),
    "get_census_reexport_series": (EXPORT_RELEASES, _PARTNER),
    "get_customs_district_exports": (EXPORT_RELEASES, _DISTRICT),
    "get_customs_district_imports": (IMPORT_RELEASES, _DISTRICT),
    "get_customs_district_reexports": (EXPORT_RELEASES, _DISTRICT),
    "get_customs_district_export_series": (EXPORT_RELEASES, _DISTRICT),
    "get_customs_district_import_series": (IMPORT_RELEASES, _DISTRICT),
    "get_customs_district_reexport_series": (EXPORT_RELEASES, _DISTRICT),
    "get_un_exports": (UN_EXPORT_RELEASES, _REPORTER),
    "get_un_imports": (UN_IMPORT_RELEASES, _REPORTER),
    "get_un_reexports": (UN_EXPORT_RELEASES, _REPORTER),
    "get_un_release_dates": (UN_EXPORT_RELEASES, ("reporter_code",)),
}
"""The sixteen tasks that look a code up, each with the release list that it reads and the
arguments that take a code."""
MOST = {
    "get_census_exports": 3,
    "get_census_imports": 3,
    "get_census_reexports": 3,
    "get_customs_district_exports": 4,
    "get_customs_district_imports": 4,
    "get_customs_district_reexports": 4,
    "get_un_exports": 4,
    "get_un_imports": 4,
    "get_un_reexports": 4,
    "get_un_release_dates": 2,
}
"""The most requests that one call of each task but a series sends, as its description states:
one for each of GATS's own lists of its codes, the release list and the data."""
MOST_OF_A_SERIES = {
    name: (62, 26) if arguments == _PARTNER else (63, 27)
    for name, (_, arguments) in CODED.items()
    if name.endswith("_series")
}
"""The same of each series, in Python and over HTTP at 60 months and over MCP at 24."""
EACH_CODE = [(name, argument) for name, (_, arguments) in CODED.items() for argument in arguments]
EACH_ID = [f"{name}-{argument}" for name, argument in EACH_CODE]


def _ask(name: str, **arguments: Any) -> Any:
    """One call of the task ``name`` for Iceland, in August 2026 or in 2019, or for
    ``arguments`` where they say otherwise."""
    task = getattr(tasks, name)
    if name == "get_un_release_dates":
        return task(arguments.pop("product_type", ProductType.X), **arguments)
    if name.startswith("get_un_"):
        return task(arguments.pop("reporter_code", "IC"), arguments.pop("year", 2019), **arguments)
    partner = arguments.pop("partner_code", "IC")
    if name.endswith("_series"):
        august = {"start_year": 2026, "start_month": 8, "end_year": 2026, "end_month": 8}
        return task(partner, **{**august, **arguments})
    return task(partner, arguments.pop("year", 2026), arguments.pop("month", 8), **arguments)


def _mount_upstream(respx_mock: respx.MockRouter, name: str) -> tuple[respx.Route, respx.Route]:
    """The release list of the task ``name`` at its own path and one route for its data.

    NOT RECORDED: a UN Trade list is the recorded one with the newer country's 2019 added in
    memory, so that a call for that reporter reaches the data (conventions §10, kind 4). The data
    of every path are the recorded ``[]`` of Bouvet Island in August 2026, GATS's answer for
    valid codes that it holds no records for (conventions §10, kind 3)."""
    release_list = CODED[name][0]
    recorded = load_fixture(FIXTURES / release_list / "all.json")
    releases = json.loads(recorded.response.body)
    if name.startswith("get_un_"):
        releases = [{**releases[0], "reporterCode": NEWER_COUNTRY}, *releases]
        assert releases[0]["statisticalYear"] == "2019"
    listed = respx_mock.get(recorded.request.url).mock(
        return_value=httpx.Response(200, json=releases)
    )
    empty = load_fixture(FIXTURES / EXPORTS / "no_data_valid_partner.json").response
    data = respx_mock.get(path__regex=r"^/api/gats/\w+/(partner|reporter)Code/").mock(
        return_value=httpx.Response(200, text=empty.body)
    )
    return listed, data


def _newer(name: str) -> dict[str, Any]:
    """Every code of the task ``name`` a newer one."""
    return {argument: NEWER[argument][0] for argument in CODED[name][1]}


@pytest.mark.parametrize("name", CODED)
def test_each_task_admits_the_codes_that_gats_added(
    newer_lists: respx.Route, respx_mock: respx.MockRouter, name: str
) -> None:
    """Each list that a newer code needs costs one request, before the release list and the
    data, the reporter and the partner sharing one; the answer names each code by GATS's own
    list. So a call sends the most that its description states, a series of one month that less
    its other months (sdk-core ADR-0074, decisions 1 and 4;
    https://github.com/xippios/sdk-usda-gats/issues/41)."""
    releases, data = _mount_upstream(respx_mock, name)
    result = _ask(name, **_newer(name))
    lists = list(dict.fromkeys(LISTS[argument] for argument in CODED[name][1]))
    sent = [str(call.request.url) for call in respx_mock.calls]
    assert sent == [*lists, *sent_urls(releases), *sent_urls(data)], "in this order"
    assert sent_urls(newer_lists) == lists
    assert releases.call_count == 1
    assert data.call_count == (0 if name == "get_un_release_dates" else 1)
    assert len(sent) == (MOST[name] if name in MOST else MOST_OF_A_SERIES[name][0] - 59)
    for argument, code in _newer(name).items():
        assert result.meta.names[argument] == {str(code): NEWER[argument][1]}
        assert result.meta.request[argument] == code
    assert result.meta.notes == []


@pytest.mark.parametrize(("name", "argument"), EACH_CODE, ids=EACH_ID)
def test_a_newer_code_beside_packaged_ones_reads_its_own_list_once_a_day(
    newer_lists: respx.Route, respx_mock: respx.MockRouter, name: str, argument: str
) -> None:
    """The other codes of the call are packaged and cost nothing. With the responses of the
    client's cache dropped, a second call asks for the release list and the data again and for no
    list of codes, which core keeps apart for a day (sdk-core ADR-0074, decision 1)."""
    releases, data = _mount_upstream(respx_mock, name)
    code, label = NEWER[argument]
    for calls in (1, 2):
        result = _ask(name, **{argument: code})
        assert result.meta.names[argument] == {str(code): label}
        assert sent_urls(newer_lists) == [LISTS[argument]], "its own list, once"
        assert releases.call_count == calls
        assert data.call_count == (0 if name == "get_un_release_dates" else calls)
        client.config.cache.clear()  # type: ignore[union-attr]


def test_a_newer_partner_and_a_newer_district_keep_and_name_their_records(
    newer_lists: respx.Route, replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The district is kept after the request as a packaged one is, and every code of the rows
    has a name, so no note says that one has none.
    NOT RECORDED: Iceland's recorded district exports with the partner's code and district 10's
    id changed in memory to the newer ones (conventions §10, kind 4)."""
    replay_fixture(EXPORT_RELEASES, "all")
    ids = {10: NEWER_DISTRICT}
    rows = [
        {
            **row,
            "countryCode": NEWER_COUNTRY,
            "customsDistrictId": ids.get(row["customsDistrictId"], row["customsDistrictId"]),  # type: ignore[call-overload]
        }
        for row in _recorded(DISTRICT_EXPORTS, "IC_2026_8")
    ]
    respx_mock.get(IC_DISTRICT_EXPORTS_URL.replace("/IC/", f"/{NEWER_COUNTRY}/")).mock(
        return_value=httpx.Response(200, json=rows)
    )
    result = tasks.get_customs_district_exports(
        NEWER_COUNTRY, 2026, 8, customs_district_id=NEWER_DISTRICT
    )
    assert len(result.data) == 16, "the records of district 10, New York"
    assert {(r.country_code, r.customs_district_id) for r in result.data} == {
        (NEWER_COUNTRY, NEWER_DISTRICT)
    }
    assert result.meta.names["partner_code"] == {NEWER_COUNTRY: "Country Added Since"}
    assert result.meta.names["country_code"] == {NEWER_COUNTRY: "Country Added Since"}
    assert result.meta.names["customs_district_id"] == {str(NEWER_DISTRICT): "DISTRICT ADDED SINCE"}
    assert result.meta.notes == []
    assert sent_urls(newer_lists) == [COUNTRY_LIST_URL, DISTRICT_LIST_URL]


def test_a_newer_partner_and_a_newer_hs6_code_keep_and_name_their_records(
    newer_lists: respx.Route, replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The UN Trade filters keep the records of a newer partner and a newer six-digit code after
    the one data request, and the answer names both.
    NOT RECORDED: Iceland's recorded exports of 2019 with the codes of one record, codlet fillets
    to the United States, changed in memory to the newer ones (conventions §10, kind 4)."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    codes = {"partnerCountryCode": NEWER_COUNTRY, "hS6Code": NEWER_HS6}
    rows = [
        {**row, **codes} if (row["partnerCountryCode"], row["hS6Code"]) == ("US", "030444") else row
        for row in _recorded(UN_EXPORTS, "IC_2019")
    ]
    respx_mock.get(IC_UN_EXPORTS_URL).mock(return_value=httpx.Response(200, json=rows))
    result = tasks.get_un_exports(
        "IC", 2019, partner_country_code=NEWER_COUNTRY, hs6_code=NEWER_HS6
    )
    (record,) = result.data
    assert (record.partner_country_code, record.hs6_code) == (NEWER_COUNTRY, NEWER_HS6)
    assert record.value == Decimal("104692323.0")
    assert result.meta.names["partner_country_code"] == {NEWER_COUNTRY: "Country Added Since"}
    assert result.meta.names["hs6_code"] == {NEWER_HS6: "Code Added Since"}
    assert result.meta.notes == []
    assert sent_urls(newer_lists) == [COUNTRY_LIST_URL, HS6_LIST_URL]


def test_a_newer_reporter_without_a_listed_year_is_the_empty_list_with_a_note(
    newer_lists: respx.Route, replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """The UN Trade feed is frozen, so its recorded lists hold no year of a reporter that GATS
    added since: 2019 is a year GATS holds no data for, and no data request goes out."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    result = tasks.get_un_exports(NEWER_COUNTRY, 2019)
    assert result.data == []
    (note,) = result.meta.notes
    assert note.startswith("GATS holds no UN Trade exports for reporter Q9 in 2019: ")
    assert note.endswith(READ)
    assert result.meta.names == {"reporter_code": {NEWER_COUNTRY: "Country Added Since"}}
    sent = [str(call.request.url) for call in respx_mock.calls]
    assert sent == [*sent_urls(newer_lists), UN_EXPORT_RELEASES_URL]


def test_an_hs6_prefix_is_looked_up_in_no_list(
    newer_lists: respx.Route, respx_mock: respx.MockRouter
) -> None:
    """A prefix is digits and no code of a list, so one that no packaged code starts with selects
    nothing and costs nothing."""
    _mount_upstream(respx_mock, "get_un_exports")
    assert tasks.get_un_exports("IC", 2019, hs6_code="99999").data == []
    assert not newer_lists.calls


REASONS = {
    "partner_code": "GATS answers an unknown partner code with an empty result, the same as a "
    "partner without trade, so the package refuses it.",
    "customs_district_id": "The customs-district operations take no district; the task keeps this "
    "district's records after the call, so an id that the list lacks would give an empty result, "
    "and the package refuses it. list_customs_districts (over MCP, the tool "
    "usda_gats_list_customs_districts) lists the packaged ids.",
    "reporter_code": "GATS answers an unknown reporter code with an empty result, as it answers a "
    "year without data, so the package refuses it.",
    "partner_country_code": "The UN Trade operations take no partner: the task keeps this "
    "partner's records after the call, so a code that the list lacks would give an empty result, "
    "and the package refuses it.",
    "hs6_code": "The UN Trade operations take no product: the task keeps the records whose HS6 "
    "code starts with hs6_code after the call, and every HS6 code of the recorded UN Trade "
    "answers is one of GATS's HS6 list, so a full code that the list lacks would give an empty "
    "result, and the package refuses it. list_hs6_commodities (over MCP, the tool "
    "usda_gats_list_hs6_commodities) lists the packaged codes.",
}
"""The end of the refusal of each argument's code, why the package refuses it."""


@pytest.mark.parametrize(("name", "argument"), EACH_CODE, ids=EACH_ID)
def test_a_code_that_gats_own_list_lacks_too_is_refused(
    newer_lists: respx.Route, respx_mock: respx.MockRouter, name: str, argument: str
) -> None:
    """Refused after the one list, naming the day on which it was read and its closest codes, a
    newer one first, before any request of the task. A second call sends nothing and says so, as
    the list is kept a day (sdk-core ADR-0074, decisions 1 and 3; conventions §5)."""
    with pytest.raises(UnknownCode) as first:
        _ask(name, **{argument: LACKING[argument]})
    assert (first.value.param, first.value.value) == (argument, LACKING[argument])
    assert first.value.closest[0] == NEWER[argument]
    fetched = first.value.fetched
    assert isinstance(fetched, datetime)
    assert abs(datetime.now(UTC) - fetched) < timedelta(minutes=1), (
        "when the list was read, with room for a clock that is set back between the two"
    )
    listed = (
        f"{LACKING[argument]!r} is not a {argument} in the {LIST_NAMES[LISTS[argument]]} list as "
        f"upstream serves it (read {fetched:%Y-%m-%d}). "
    )
    message = str(first.value)
    assert message.startswith(f"{listed}The list was read and nothing else was sent. Did you mean ")
    assert message.endswith(f"? {REASONS[argument]}")
    with pytest.raises(UnknownCode) as second:
        _ask(name, **{argument: LACKING[argument]})
    assert str(second.value).startswith(f"{listed}Nothing was sent. Did you mean ")
    assert sent_urls(newer_lists) == [LISTS[argument]]
    assert len(respx_mock.calls) == 1


def test_an_unknown_partner_without_a_close_code_points_to_the_list_task(
    replay_fixture: ReplayFixture,
) -> None:
    """The whole text of one refusal, by the code of GATS's recorded empty answer for an unknown
    partner, ``ZZ``, to which no code of GATS's recorded list is close."""
    replay_fixture(COUNTRY_LIST, "all")
    with pytest.raises(UnknownCode) as refused:
        tasks.get_census_exports("ZZ", 2026, 8)
    assert refused.value.closest == ()
    assert isinstance(refused.value.fetched, datetime)
    assert str(refused.value) == (
        "'ZZ' is not a partner_code in the countries list as upstream serves it (read "
        f"{refused.value.fetched:%Y-%m-%d}). The list was read and nothing else was sent. GATS's "
        "country codes are its own, two characters, as GATSData_GetCountries lists them, e.g. "
        '"CH" (China), "MX" (Mexico); list_countries (over MCP, the tool '
        "usda_gats_list_countries) lists the packaged ones and searches them by name, ISO or GENC "
        f"code. {REASONS['partner_code']}"
    )


@pytest.mark.parametrize(
    ("call", "closest"),
    [
        (lambda: tasks.get_census_imports("ch", 2026, 8), [("CH", "China")]),
        (
            lambda: tasks.get_customs_district_exports("IC", 2026, 8, customs_district_id=12),
            [(11, "PHILADELPHIA, PA."), (13, "BALTIMORE, MD."), (10, "NEW YORK, N.Y.")],
        ),
        (
            lambda: tasks.get_un_exports("IC", 2019, hs6_code="020119"),
            [
                ("020110", "Bovine Carcass Fr/Ch"),
                ("020120", "Bovine Bone In Fr/Ch"),
                ("020130", "Bovine Boneless Fr/Ch"),
            ],
        ),
    ],
    ids=["another_case", "nearest_districts", "the_same_heading"],
)
@pytest.mark.usefixtures("newer_lists")
def test_a_slip_leads_to_the_codes_close_to_it(
    call: Callable[[], object], closest: list[tuple[object, str]]
) -> None:
    """Close codes come from GATS's own list, those that the packaged one holds among them."""
    with pytest.raises(UnknownCode) as refused:
        call()
    assert list(refused.value.closest)[: len(closest)] == closest


@pytest.mark.parametrize(
    ("name", "first", "lacking", "said"),
    [
        (
            "get_customs_district_exports",
            "partner_code",
            "customs_district_id",
            "Upstream's countries and customsDistricts lists were read and nothing else was sent.",
        ),
        (
            "get_customs_district_import_series",
            "partner_code",
            "customs_district_id",
            "Upstream's countries and customsDistricts lists were read and nothing else was sent.",
        ),
        (
            "get_un_imports",
            "reporter_code",
            "partner_country_code",
            "The list was read and nothing else was sent.",
        ),
        (
            "get_un_imports",
            "partner_country_code",
            "hs6_code",
            "Upstream's countries and HS6Commodities lists were read and nothing else was sent.",
        ),
    ],
)
def test_a_code_that_gats_lacks_after_a_newer_one_says_every_list_that_was_read(
    newer_lists: respx.Route,
    respx_mock: respx.MockRouter,
    name: str,
    first: str,
    lacking: str,
    said: str,
) -> None:
    """The newer code is looked up first, so the refusal of the other names both lists, or the
    one list that both codes are looked up in."""
    with pytest.raises(UnknownCode) as refused:
        _ask(name, **{first: NEWER[first][0], lacking: LACKING[lacking]})
    assert refused.value.param == lacking
    assert said in str(refused.value)
    assert sent_urls(newer_lists) == list(dict.fromkeys([LISTS[first], LISTS[lacking]]))
    assert len(respx_mock.calls) == newer_lists.call_count


_NO_TEXT = "must be a two-character GATS country code as text"
_BAD_PARTNER: dict[str, tuple[dict[str, object], str]] = {
    "partner_type": ({"partner_code": 9}, f"partner_code {_NO_TEXT}"),
    "partner_iso": ({"partner_code": "ISL"}, "Did you mean IC (Iceland)?"),
}
_BAD_MONTH: dict[str, tuple[dict[str, object], str]] = {
    "year": ({"year": 26}, "year must be a four-digit year"),
    "month": ({"month": 13}, "month must be a whole number from 1"),
    "hs10_code": ({"hs10_code": "03.04"}, "hs10_code must be 1 to 10 digits"),
}
_BAD_RANGE: dict[str, tuple[dict[str, object], str]] = {
    "start_year": ({"start_year": 26}, "year must be a four-digit year"),
    "start_month": ({"start_month": 0}, "month must be a whole number from 1"),
    "end_year": ({"end_year": 20260}, "year must be a four-digit year"),
    "end_month": ({"end_month": 13}, "month must be a whole number from 1"),
    "order": ({"end_month": 7}, "the range starts at 2026-08, after its end 2026-07"),
    "span": ({"start_year": 2021}, "2021-08 to 2026-08 is 61 months"),
    "hs10_code": ({"hs10_code": "03.04"}, "hs10_code must be 1 to 10 digits"),
}
_BAD_DISTRICT: dict[str, tuple[dict[str, object], str]] = {
    "district_type": ({"customs_district_id": "62"}, "customs_district_id must be an integer"),
    **_BAD_PARTNER,
}
_BAD_UN: dict[str, tuple[dict[str, object], str]] = {
    "year": ({"year": 19}, "year must be a four-digit year"),
    "reporter_type": ({"reporter_code": 9}, f"reporter_code {_NO_TEXT}"),
    "reporter_iso": ({"reporter_code": "ISL"}, "Did you mean IC (Iceland)?"),
    "partner_type": ({"partner_country_code": 9}, f"partner_country_code {_NO_TEXT}"),
    "partner_iso": ({"partner_country_code": " chn "}, "Did you mean CH (China)?"),
    "hs6_shape": ({"hs6_code": "0201401"}, "hs6_code must be 1 to 6 digits"),
}
_BAD_RELEASE_DATES: dict[str, tuple[dict[str, object], str]] = {
    "product_type": ({"product_type": "Q"}, 'product_type must be "X" (exports)'),
    "statistical_year": ({"statistical_year": 19}, "statistical_year must be a four-digit year"),
}


def _bad_arguments(name: str) -> dict[str, tuple[dict[str, object], str]]:
    """Each argument of the task ``name`` that a check without a request refuses."""
    if name == "get_un_release_dates":
        return _BAD_RELEASE_DATES
    if name.startswith("get_un_"):
        return _BAD_UN
    bad = _BAD_RANGE if name.endswith("_series") else _BAD_MONTH
    return {**bad, **_BAD_DISTRICT} if "district" in name else bad


BESIDE_A_NEWER_CODE = [
    pytest.param(name, bad, words, id=f"{name}-{case}")
    for name in CODED
    for case, (bad, words) in _bad_arguments(name).items()
]
"""Each argument of each task that a check without a request refuses, beside newer codes."""


@pytest.mark.usefixtures("newer_lists")
@pytest.mark.parametrize(("name", "bad", "words"), BESIDE_A_NEWER_CODE)
def test_a_bad_argument_beside_a_newer_code_sends_no_request(
    respx_mock: respx.MockRouter, name: str, bad: dict[str, object], words: str
) -> None:
    """Every check that sends nothing comes before the first look-up, the other codes' type and
    their ISO or GENC codes among them, so that its refusal still says truly that nothing was
    sent (conventions §5; sdk-core ADR-0074)."""
    with pytest.raises(InvalidRequestError, match=re.escape(words)) as refused:
        _ask(name, **{**_newer(name), **bad})
    assert "Nothing was sent." in str(refused.value)
    assert not respx_mock.calls


def test_a_shared_iso_code_beside_a_newer_code_reads_the_release_list_alone(
    newer_lists: respx.Route, replay_fixture: ReplayFixture, respx_mock: respx.MockRouter
) -> None:
    """``AUS`` is refused once the release list ranked ``AS`` and ``A2``, before the newer
    reporter is looked up, so its refusal says truly that nothing else was sent."""
    replay_fixture(UN_EXPORT_RELEASES, "all")
    with pytest.raises(UnknownCode) as refused:
        tasks.get_un_exports(NEWER_COUNTRY, 2019, partner_country_code="AUS")
    assert refused.value.param == "partner_country_code"
    assert "was read to rank the codes, and nothing else was sent." in str(refused.value)
    assert "Did you mean AS (Australia), A2 (Australia)?" in str(refused.value)
    assert not newer_lists.calls
    assert len(respx_mock.calls) == 1


LOOKED_UP = {
    "partner_code": "partner Q9 in GATS's own list of countries",
    "customs_district_id": "customs district 62 in GATS's own list of customsDistricts",
    "reporter_code": "reporter Q9 in GATS's own list of countries",
    "partner_country_code": "partner Q9 in GATS's own list of countries",
    "hs6_code": "HS6 code 020140 in GATS's own list of HS6Commodities",
}
"""What a task's own refusal says of a newer code of each argument."""
LATER: dict[str, dict[str, object]] = {
    name: {"year": 2020}
    if name.startswith("get_un_")
    else ({"end_month": 9} if name.endswith("_series") else {"month": 9})
    for name in CODED
    if name != "get_un_release_dates"
}
"""A month or a year after the latest of the release list of each task that refuses one."""


@pytest.mark.parametrize("name", LATER)
def test_a_period_not_released_names_the_list_in_which_a_newer_code_was_looked_up(
    newer_lists: respx.Route, respx_mock: respx.MockRouter, name: str
) -> None:
    """The task's own refusal after a look-up names each newer code with GATS's own list, then
    what it said before: that the release list was read and no data requested. Core tells no task
    whether a look-up read the list or found it kept, so the second call, which finds it kept,
    says the same (conventions §5)."""
    _mount_upstream(respx_mock, name)
    said = " and ".join(LOOKED_UP[argument] for argument in CODED[name][1])
    for _ in range(2):
        with pytest.raises(NotFoundError) as refused:
            _ask(name, **_newer(name), **LATER[name])
        assert f" The call looked up {said}. {READ} It was fetched at " in refused.value.message
    assert len(respx_mock.calls) == len({LISTS[argument] for argument in CODED[name][1]}) + 1


@pytest.mark.parametrize("name", LATER)
def test_a_period_not_released_says_of_packaged_codes_what_it_said(
    respx_mock: respx.MockRouter, name: str
) -> None:
    """Where the packaged lists hold every code no list was looked in, and the refusal's words
    stay as they were."""
    _mount_upstream(respx_mock, name)
    packaged = {"partner_code": "IC", "customs_district_id": 10, "reporter_code": "IC"}
    codes = {**packaged, "partner_country_code": "US", "hs6_code": "030444"}
    with pytest.raises(NotFoundError) as refused:
        _ask(name, **{argument: codes[argument] for argument in CODED[name][1]}, **LATER[name])
    assert f". {READ} It was fetched at " in refused.value.message
    assert "looked up" not in refused.value.message
    assert len(respx_mock.calls) == 1


@pytest.mark.parametrize("name", [name for name in CODED if CODED[name][1] == _DISTRICT])
def test_a_leafs_month_with_a_newer_district_says_what_was_looked_up(
    newer_lists: respx.Route, respx_mock: respx.MockRouter, name: str
) -> None:
    """``D1`` (Denmark) holds no trade after 198712, so the call asks for no data, yet GATS's
    list was read for the district: the note says that in place of ``Nothing was sent.``
    (conventions §5). With a packaged district it keeps its words."""
    result = _ask(name, partner_code="D1", customs_district_id=NEWER_DISTRICT)
    assert result.data == []
    (note,) = result.meta.notes
    assert note == D1_2026_08.replace(
        "Nothing was sent.",
        "The call looked up customs district 62 in GATS's own list of customsDistricts. No data "
        "was requested.",
    )
    assert result.meta.retrieved_at == COUNTRIES_FETCHED
    assert sent_urls(newer_lists) == [DISTRICT_LIST_URL]
    packaged = _ask(name, partner_code="D1", customs_district_id=10)
    assert packaged.meta.notes == [D1_2026_08]
    assert len(respx_mock.calls) == 1


@pytest.mark.anyio
@pytest.mark.usefixtures("restore_series_ceiling", "newer_lists")
@pytest.mark.parametrize("months", [60, 24])
@pytest.mark.parametrize("name", MOST_OF_A_SERIES)
async def test_the_longest_series_sends_the_most_that_its_description_states(
    respx_mock: respx.MockRouter, name: str, months: int
) -> None:
    """Every code newer and every month of the ceiling asked for: one request a month, one for
    the release list and one for each of GATS's own lists. The ceiling is the longest that
    ``--series-months`` sets, which is Python's and HTTP's too, and the MCP server's default."""
    _mount_upstream(respx_mock, name)
    tasks.mcp_apply_options(argparse.Namespace(series_months=months))
    first = {60: (2021, 9), 24: (2024, 9)}[months]
    arguments = {"start_year": first[0], "start_month": first[1], "end_year": 2026, "end_month": 8}
    await mcp_call(server, f"usda_gats_{name}", {**_newer(name), **arguments})
    assert len(respx_mock.calls) == MOST_OF_A_SERIES[name][0 if months == 60 else 1]


OWN_LISTS = {
    _PARTNER: "GATS's own countries list for a code that the packaged one lacks",
    _DISTRICT: "GATS's own countries and customs districts lists for a code that the packaged "
    "ones lack",
    _REPORTER: "GATS's own countries and HS6 lists for a code that the packaged ones lack",
    ("reporter_code",): "GATS's own countries list for a code that the packaged one lacks",
}
"""The requests of a look-up as the description of a task names them, by the codes it takes."""


@pytest.mark.parametrize("name", CODED)
def test_each_description_states_the_look_up_and_the_most_that_one_call_sends(name: str) -> None:
    """Conventions §8 and sdk-core ADR-0061, decision 8: the requests of one call with core's
    attempts, one more for each of GATS's own lists, which the tests of the admitted codes and of
    the longest series send. The family check holds each text under 1,000 characters."""
    from xippios.core.mcp.server import _description

    description = " ".join(_description(getattr(tasks, name)).split())
    attempts = client.config.retry.max_attempts
    if name in MOST:
        bound = f"At most {MOST[name]} requests, {MOST[name] * attempts} attempts with retries"
    else:
        python, mcp = MOST_OF_A_SERIES[name]
        bound = (
            f"At most {python} requests, {python * attempts} attempts with retries, in Python and "
            f"over HTTP, and {mcp} in {mcp * attempts} on the MCP server at its default ceiling "
            "of 24 months"
        )
    assert f"{bound}: {OWN_LISTS[CODED[name][1]]}, " in description
    assert len(description) < 1000


@pytest.mark.anyio
@pytest.mark.parametrize(("name", "argument"), EACH_CODE, ids=EACH_ID)
async def test_each_line_of_a_code_states_its_look_up(name: str, argument: str) -> None:
    """Conventions §5 and §8: an agent reads at the argument what a code that the packaged list
    lacks costs, how long GATS's list is kept and that a code which it lacks too is refused."""
    tools = {listed.name: listed for listed in await server.list_tools()}
    line = tools[f"usda_gats_{name}"].input_schema["properties"][argument]["description"]
    close = "nearest ids" if argument == "customs_district_id" else "closest codes"
    assert (
        "that the packaged list lacks costs one request for GATS's own list, kept a day, and is "
        f"refused, naming the {close}, where that list lacks it too"
    ) in " ".join(line.split())
