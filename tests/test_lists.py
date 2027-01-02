"""The list tasks: five answer from the packaged lists, or on request GATS's own, one fetches live.

The packaged files hold the records recorded in ``tests/fixtures/<wrapper>/all.json``,
which the refresh of 2026-10-28 fetched unchanged, so a task returning exactly what the
endpoint wrapper parses from that recording proves the package answers what upstream
answered.
Every test here runs with ``respx`` active: a request no route matches fails loudly, and
each packaged-list test checks that the tasks sent none. ``list_commodities`` replays the
HS10 recording through the client, and the wrapper keeps the records it parsed for a day;
core's plugin empties every ``MemoryCache`` and every ``ParsedKeep`` around each offline
test (sdk-core ADR-0035, sdk-core ADR-0075). Three tests of the kept list serve a body that
GATS was not recorded sending, the recorded list cut to its first record, alone or followed
by white space past the cache's bound, and a 200 that is no list, and each says so where it
builds it (conventions §10).

Under ``origin="upstream"`` the five read GATS's own list (sdk-core ADR-0074, decision 5;
https://github.com/xippios/sdk-usda-gats/issues/41), in these tests the same recordings. No
recording holds a code that GATS added after the package was built, so the tests of one read
``newer_lists`` of ``conftest.py``, the recorded lists with one record added to each in memory.
"""

import inspect
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from xippios.core import (
    Answer,
    InvalidRequestError,
    PackagedList,
    UnknownCode,
    ValidationError,
)
from xippios.core.client import cache_key
from xippios.core.testing import (
    ReplayFixture,
    assert_time_between,
    load_fixture,
    mcp_call,
    sent_urls,
)

from xippios.usda.gats import api, tasks
from xippios.usda.gats._client import (
    API_KEY_ENV,
    BASE_URL,
    CACHE_MAX_BYTES,
    COMMODITIES_TTL,
    cache,
    client,
)
from xippios.usda.gats.enums import UnitOfMeasureId
from xippios.usda.gats.mcp import server
from xippios.usda.gats.models import Commodity, CustomsDistrict, Region, UnitOfMeasure
from xippios.usda.gats.params import PACKAGE

LISTS: list[tuple[str, str, str, str, int, dict[str, Any]]] = [
    # task, packaged list, its wrapper, operation it came from, records, meta.request
    # without filters, which leaves out a filter not given (sdk-core ADR-0041, decision 3)
    ("list_regions", "regions", "get_regions", "GATSData_GetRegions", 15, {}),
    ("list_countries", "countries", "get_countries", "GATSData_GetCountries", 322, {}),
    (
        "list_hs6_commodities",
        "HS6Commodities",
        "get_hs6_commodities",
        "GATSData_GetHS6Commodities",
        2909,
        {},
    ),
    (
        "list_units_of_measure",
        "unitsOfMeasure",
        "get_units_of_measure",
        "GATSData_GetUnitsOfMeasure",
        108,
        {},
    ),
    (
        "list_customs_districts",
        "customsDistricts",
        "get_customs_districts",
        "GATSData_GetCustomsDistricts",
        53,
        {},
    ),
]
IDS = [task for task, *_ in LISTS]
FETCHED = {
    "regions": datetime(2026, 10, 28, 19, 22, 39, tzinfo=UTC),
    "countries": datetime(2026, 10, 28, 19, 22, 40, tzinfo=UTC),
    "HS6Commodities": datetime(2026, 10, 28, 19, 22, 42, tzinfo=UTC),
    "unitsOfMeasure": datetime(2026, 10, 28, 19, 22, 43, tzinfo=UTC),
    "customsDistricts": datetime(2026, 10, 28, 19, 22, 42, tzinfo=UTC),
}
"""When the refresh of 2026-10-28 fetched each packaged list, to the second (UTC)."""
WHOLE = ["list_regions", "list_countries", "list_units_of_measure", "list_customs_districts"]
"""The lists that reach an agent whole over MCP: three within the default cap, the
countries through a cap of their own (``tasks.MCP_CAPS``, sdk-core ADR-0038)."""
CAP = 200
"""The family's default MCP result cap in rows (conventions §8)."""
COMMODITIES_URL = f"{BASE_URL}/api/gats/commodities"
COMMODITIES_FIXTURE = Path(__file__).parent / "fixtures" / "get_commodities" / "all.json"
HS6_NOTE = (
    "filter by search, on the code, the name and the description, e.g. 'wheat', or by "
    "hs6_code (a code or a prefix such as '0201') to see the rest"
)
COMMODITIES_NOTE = (
    "filter by search (name or description, e.g. 'wheat'), by hs10_code (a code or a "
    "prefix such as '0201') or by product_type ('X' exports, 'M' imports) to see the rest"
)
REGIONS_TASK = "list_regions (over MCP, the tool usda_gats_list_regions)"
"""The regions list task as a refusal of a region names it, with its MCP tool."""
REGION_REASON = (
    "list_countries keeps the countries of region_code, so a region that the list lacks would "
    "keep no country, and the package refuses it."
)
"""Why ``list_countries`` refuses a ``region_code`` that the list named before it lacks, the
packaged one or GATS's own."""
NEWER_BY_ORIGIN = "origin='upstream' looks a newer code up in GATS's own list."
"""The way to a newer code, which a refusal of ``list_countries`` under ``packaged`` names."""
REGION_AS_TEXT = "region_code must be one GATS region code as text"
"""How ``list_countries`` refuses a ``region_code`` that is no text, a list of codes among them."""


def _fetched(name: str) -> datetime:
    """``fetched`` as the packaged file stores it, read from the file itself: the UTC time
    of the fetch to the second, as ``PackagedList.write`` writes it (conventions §3)."""
    path = resources.files("xippios.usda.gats").joinpath("reference", f"{name}.json")
    fetched = json.loads(path.read_text(encoding="utf-8"))["fetched"]
    assert isinstance(fetched, str)
    return datetime.fromisoformat(fetched)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("task", "name", "wrapper", "endpoint", "count", "request_"), LISTS, ids=IDS
)
async def test_list_answers_the_recorded_records_without_a_call(
    replay_fixture: ReplayFixture,
    respx_mock: respx.MockRouter,
    task: str,
    name: str,
    wrapper: str,
    endpoint: str,
    count: int,
    request_: dict[str, Any],
) -> None:
    """The recording is mounted, so a call would succeed silently; none is made."""
    route = replay_fixture(wrapper, "all")
    result = await getattr(tasks, f"{task}_async")()
    assert not respx_mock.calls, f"{task} called upstream"
    recorded = (await getattr(api, wrapper)()).payload
    assert route.call_count == 1, "the one call is the wrapper's"
    assert result.data == recorded, "same records, same values, upstream order"
    assert len(result.data) == count
    assert result.meta.source == "usda-gats"
    assert result.meta.endpoint == endpoint
    assert result.meta.retrieved_at == _fetched(name), "when the package fetched the list"
    assert result.meta.retrieved_at == PackagedList.load(PACKAGE, name).fetched
    assert result.meta.retrieved_at == FETCHED[name]
    assert result.meta.vintage is None, "upstream gives the list no version; a day is none"
    assert result.meta.published_at is None
    assert result.meta.total is None
    assert result.meta.request == request_


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("task", "name", "endpoint", "request_"),
    [
        (task, name, endpoint, request_)
        for task, name, _, endpoint, _, request_ in LISTS
        if task in WHOLE
    ],
    ids=WHOLE,
)
async def test_list_tool_end_to_end_is_whole(
    respx_mock: respx.MockRouter,
    task: str,
    name: str,
    endpoint: str,
    request_: dict[str, Any],
) -> None:
    """Regions, countries, units and districts reach an agent whole, without a note."""
    payload = await mcp_call(server, f"usda_gats_{task}", {})
    rows = [record.model_dump(mode="json") for record in getattr(tasks, task)().data]
    assert payload["data"] == rows
    assert "note" not in payload
    assert payload["meta"]["source"] == "usda-gats"
    assert payload["meta"]["endpoint"] == endpoint
    assert datetime.fromisoformat(payload["meta"]["retrieved_at"]) == _fetched(name)
    assert payload["meta"]["vintage"] is None
    assert payload["meta"]["published_at"] is None
    assert payload["meta"]["request"] == request_
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_countries_over_mcp_are_whole_without_a_filter_and_with_one(
    respx_mock: respx.MockRouter,
) -> None:
    """More countries than the default cap of 200 rows: ``list_countries``'s own cap of
    400 rows or 100,000 bytes lets all 322 through, about 57 KB, the last code
    included; every region and a search come back whole as well."""
    every = await mcp_call(server, "usda_gats_list_countries", {})
    countries = tasks.list_countries().data
    assert every["data"] == [country.model_dump(mode="json") for country in countries]
    assert len(every["data"]) == 322 > CAP, "past the default cap"
    assert "note" not in every
    assert every["data"][-1]["country_code"] == countries[-1].country_code
    compact = json.dumps(every["data"], separators=(",", ":")).encode()
    assert 64 * 1024 > len(compact) > 50_000
    regions = Counter(country.region_code for country in countries)
    for region_code, count in regions.items():
        payload = await mcp_call(server, "usda_gats_list_countries", {"region_code": region_code})
        assert len(payload["data"]) == count, region_code
        assert "note" not in payload, region_code
        assert payload["meta"]["request"] == {"region_code": region_code}
    united = await mcp_call(server, "usda_gats_list_countries", {"search": "united"})
    assert [row["country_code"] for row in united["data"]] == ["AE", "U0", "UK", "US"]
    assert not respx_mock.calls


def test_every_country_region_is_listed(respx_mock: respx.MockRouter) -> None:
    regions = tasks.list_regions().data
    assert regions[0] == Region(region_code="R05", region_name="North America")
    codes = {r.region_code for r in regions}
    assert {c.region_code for c in tasks.list_countries().data} <= codes
    by_region = {code: tasks.list_countries(region_code=code).data for code in codes}
    assert sum(len(countries) for countries in by_region.values()) == 322
    assert not respx_mock.calls


def test_list_countries_by_region(respx_mock: respx.MockRouter) -> None:
    every = tasks.list_countries().data
    north_america = tasks.list_countries(region_code="R05")
    assert [c.country_code for c in north_america.data] == ["CA", "GL", "MX", "SB", "US"]
    assert north_america.data == [c for c in every if c.region_code == "R05"], "upstream order"
    assert north_america.meta.request == {"region_code": "R05"}
    assert len(tasks.list_countries(region_code="R40").data) == 9
    assert len(tasks.list_countries(region_code="R55").data) == 67
    assert not respx_mock.calls


def test_a_region_no_country_carries_is_refused_naming_the_closest(
    respx_mock: respx.MockRouter,
) -> None:
    """Every region of the packaged regions list holds a country of the packaged countries
    list, so a region that list lacks is one no record carries: it is refused, naming the
    closest regions, where it answered an empty list, and nothing is sent, as for any
    packaged list (sdk-core ADR-0045; https://github.com/xippios/sdk-usda-gats/issues/31)."""
    for region in tasks.list_regions().data:
        assert tasks.list_countries(region_code=region.region_code).data, region.region_code
    with pytest.raises(UnknownCode) as lower:
        tasks.list_countries(region_code="r05")
    assert (lower.value.param, lower.value.value, lower.value.list_name) == (
        "region_code",
        "r05",
        "regions",
    )
    assert lower.value.closest[0] == ("R05", "North America"), "spelled as list_regions has it"
    assert lower.value.message.startswith(
        "'r05' is not a region_code in the packaged regions list (fetched 2026-10-28). "
        "Nothing was sent. Did you mean R05 (North America)"
    )
    assert f" {REGION_REASON} {NEWER_BY_ORIGIN} " in lower.value.message
    with pytest.raises(UnknownCode) as unknown:
        tasks.list_countries(region_code="Atlantis")
    assert unknown.value.closest == ()
    assert REGIONS_TASK in unknown.value.message, "no region is close: the list task"
    for no_text in (5, ["R05"]):
        with pytest.raises(InvalidRequestError, match=REGION_AS_TEXT) as refused:
            tasks.list_countries(region_code=no_text)  # type: ignore[arg-type]
        assert f"got {no_text!r}. Nothing was sent." in refused.value.message
        assert NEWER_BY_ORIGIN not in refused.value.message, "no list holds such a value"
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_a_region_no_country_carries_is_an_error_over_mcp(
    respx_mock: respx.MockRouter,
) -> None:
    with pytest.raises(AssertionError, match="error: UnknownCode: 'R00' is not a region_code"):
        await mcp_call(server, "usda_gats_list_countries", {"region_code": "R00"})
    assert not respx_mock.calls


COUNTRIES_TASK = "list_countries (over MCP, the tool usda_gats_list_countries)"
"""The countries list task as a refusal of a country code names it, with its MCP tool."""
PARENT_REASON = (
    "list_countries keeps the countries whose countryParentCode is country_parent_code, and "
    "every countryParentCode is a code of the countries list, so a code that the list lacks "
    "would keep no country, and the package refuses it."
)
"""Why ``list_countries`` refuses a ``country_parent_code`` that the list named before it lacks,
the packaged one or GATS's own."""


def test_country_parent_code_keeps_a_parent_and_its_children(
    respx_mock: respx.MockRouter,
) -> None:
    """``country_parent_code``, named after upstream's ``countryParentCode`` that it reads,
    keeps the countries that name the code as their parent, by equality after the packaged
    list is read: ``AS`` (Australia, discontinued in 198712) keeps itself, ``A2`` (Australia)
    and four islands, in upstream order, while ``A2``, a listed code that no record names as
    its parent, keeps none (sdk-core ADR-0061, decision 2;
    https://github.com/xippios/sdk-usda-gats/issues/38). Every country has one parent, so the
    parents' answers together are the whole list, and the code asked for is named in
    ``meta.names`` whether the answer has rows or none (sdk-core ADR-0067, decision 3)."""
    every = tasks.list_countries().data
    australia = tasks.list_countries(country_parent_code="AS")
    assert [c.country_code for c in australia.data] == ["AS", "A2", "CK", "HM", "KT", "NF"]
    assert australia.data == [c for c in every if c.country_parent_code == "AS"], "upstream order"
    assert australia.meta.request == {"country_parent_code": "AS"}
    assert australia.meta.names["country_parent_code"] == {"AS": "Australia"}
    child = tasks.list_countries(country_parent_code="A2")
    assert child.data == []
    assert child.meta.request == {"country_parent_code": "A2"}
    assert child.meta.names["country_parent_code"] == {"A2": "Australia"}
    assert [c.country_code for c in tasks.list_countries(country_parent_code="Y1").data] == [
        "Y1",
        "A1",
        "DO",
        "GJ",
        "AC",
        "AV",
        "MH",
        "ST",
        "VC",
        "VI",
    ]
    parents = {c.country_parent_code for c in every}
    assert len(parents) == 256
    assert sum(len(tasks.list_countries(country_parent_code=p).data) for p in parents) == 322
    both = tasks.list_countries(region_code="R70", country_parent_code="AS", search="island")
    assert [c.country_code for c in both.data] == ["CK", "HM", "KT", "NF"]
    assert both.meta.request == {
        "region_code": "R70",
        "search": "island",
        "country_parent_code": "AS",
    }
    assert not respx_mock.calls


def test_a_parent_the_countries_list_lacks_is_refused_naming_the_closest(
    respx_mock: respx.MockRouter,
) -> None:
    """Every ``countryParentCode`` of the packaged list is a code of that list, so a code it
    lacks is one no record names as its parent: it is refused before any request, as a
    ``region_code`` the regions list lacks is, naming the closest codes or, where none is
    close, the list task (https://github.com/xippios/sdk-usda-gats/issues/31). The refusal names
    ``origin`` as the way to a newer code, but not for an ISO code, which no list of GATS's
    holds."""
    with pytest.raises(UnknownCode) as lower:
        tasks.list_countries(country_parent_code="as")
    assert (lower.value.param, lower.value.value, lower.value.list_name) == (
        "country_parent_code",
        "as",
        "countries",
    )
    assert lower.value.closest[0] == ("AS", "Australia")
    assert lower.value.message.startswith(
        "'as' is not a country_parent_code in the packaged countries list (fetched "
        "2026-10-28). Nothing was sent. Did you mean AS (Australia)"
    )
    assert f" {PARENT_REASON} {NEWER_BY_ORIGIN} " in lower.value.message
    with pytest.raises(UnknownCode) as unknown:
        tasks.list_countries(country_parent_code="ZZ")
    assert unknown.value.closest == ()
    assert COUNTRIES_TASK in unknown.value.message, "no code is close: the list task"
    assert f" {PARENT_REASON} {NEWER_BY_ORIGIN} " in unknown.value.message
    with pytest.raises(UnknownCode, match=r"Did you mean CH \(China\)\?") as iso:
        tasks.list_countries(country_parent_code="CHN")
    assert iso.value.message.endswith(PARENT_REASON)
    with pytest.raises(InvalidRequestError, match=r"^country_parent_code must be a two-character"):
        tasks.list_countries(country_parent_code=5)  # type: ignore[arg-type]
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_country_parent_code_over_mcp(respx_mock: respx.MockRouter) -> None:
    """The tool takes the filter and names the code asked for; an unknown code is its
    error, and the cap's note, for a list grown past the cap, names the filter."""
    tool = "usda_gats_list_countries"
    payload = await mcp_call(server, tool, {"country_parent_code": "AS"})
    assert [row["country_code"] for row in payload["data"]] == [
        "AS",
        "A2",
        "CK",
        "HM",
        "KT",
        "NF",
    ]
    assert payload["meta"]["request"] == {"country_parent_code": "AS"}
    with pytest.raises(AssertionError, match="error: UnknownCode: 'ZZ' is not a country_parent"):
        await mcp_call(server, tool, {"country_parent_code": "ZZ"})
    note = tasks.MCP_CAPS["list_countries"].note
    assert note is not None
    assert "country_parent_code" in note
    assert not respx_mock.calls


def test_list_countries_search_matches_code_name_iso_and_genc(
    respx_mock: respx.MockRouter,
) -> None:
    united = tasks.list_countries(search="united")
    assert [c.country_code for c in united.data] == ["AE", "U0", "UK", "US"]
    assert united.meta.request == {"search": "united"}
    assert tasks.list_countries(search="UNITED").data == united.data
    china = tasks.list_countries(search="CHN").data
    assert [(c.country_code, c.iso3_code, c.genc_code) for c in china] == [("CH", "CHN", "CHN")]
    assert tasks.list_countries(search="chn").data == china
    assert [c.country_code for c in tasks.list_countries(search="che").data] == [
        "SE",  # Seychelles, by its name
        "SZ",  # Switzerland, by its ISO code CHE; discontinued in 198712
        "SR",  # Switzerland, by its ISO and GENC code CHE
        "V5",  # Seychelles and Dependents, by its name
    ]
    caribbean = tasks.list_countries(search="x21").data
    assert [(c.country_code, c.genc_code) for c in caribbean] == [("01", None)], "an ISO-only code"
    both = tasks.list_countries(region_code="R05", search="united")
    assert [c.country_code for c in both.data] == ["US"]
    assert both.meta.request == {"region_code": "R05", "search": "united"}
    assert tasks.list_countries(search="atlantis").data == []
    assert not respx_mock.calls


def test_list_countries_search_skips_a_null_genc_code(respx_mock: respx.MockRouter) -> None:
    """Upstream sends ``gencCode: null`` for 79 codes; a search passes over the null
    without raising and still finds them by code, name or ISO code."""
    every = tasks.list_countries().data
    assert sum(c.genc_code is None for c in every) == 79
    assert tasks.list_countries(search="none").data == [], "a null is not the text 'None'"
    nulls = [c for c in tasks.list_countries(search="").data if c.genc_code is None]
    assert len(nulls) == 79, "an empty search keeps every country, nulls included"
    assert not respx_mock.calls


def test_a_search_that_is_not_text_is_refused(respx_mock: respx.MockRouter) -> None:
    for task in (tasks.list_countries, tasks.list_hs6_commodities, tasks.list_commodities):
        with pytest.raises(InvalidRequestError, match="search must be text, got 2"):
            task(search=2)  # type: ignore[arg-type]
    assert not respx_mock.calls


def test_list_hs6_commodities_search(respx_mock: respx.MockRouter) -> None:
    wheat = tasks.list_hs6_commodities(search="wheat")
    assert len(wheat.data) == 15
    assert [c.hs6_code for c in wheat.data][:4] == ["100110", "100111", "100119", "100190"]
    assert wheat.meta.request == {"search": "wheat"}
    assert tasks.list_hs6_commodities(search="WHEAT").data == wheat.data
    heading = tasks.list_hs6_commodities(search="0201").data
    assert [(c.hs6_code, c.commodity_name) for c in heading] == [
        ("020110", "Bovine Carcass Fr/Ch"),
        ("020120", "Bovine Bone In Fr/Ch"),
        ("020130", "Bovine Boneless Fr/Ch"),
    ]
    assert len(tasks.list_hs6_commodities(search="bovine").data) == 42
    assert tasks.list_hs6_commodities(search="unobtainium").data == []
    assert not respx_mock.calls


@pytest.mark.parametrize(
    ("hs6_code", "count", "first"),
    [
        ("0201", 3, ("020110", "Bovine Carcass Fr/Ch")),
        ("02", 81, ("020110", "Bovine Carcass Fr/Ch")),
        ("0", 704, ("010110", "Purebred Breeding Animal")),
        ("100190", 1, ("100190", "Wheat, except Durum")),
    ],
    ids=["heading", "chapter", "one_digit", "full_code"],
)
def test_list_hs6_commodities_hs6_code_keeps_the_codes_it_starts(
    respx_mock: respx.MockRouter, hs6_code: str, count: int, first: tuple[str, str]
) -> None:
    """``hs6_code`` keeps the packaged codes that start with it, as ``list_commodities``'
    ``hs10_code`` does, in code order, and ``meta.request`` carries it."""
    every = tasks.list_hs6_commodities().data
    result = tasks.list_hs6_commodities(hs6_code=hs6_code)
    assert len(result.data) == count
    assert (result.data[0].hs6_code, result.data[0].commodity_name) == first
    assert result.data == [c for c in every if c.hs6_code.startswith(hs6_code)], "code order"
    assert result.meta.request == {"hs6_code": hs6_code}
    assert result.meta.retrieved_at == _fetched("HS6Commodities")
    assert not respx_mock.calls


def test_list_hs6_commodities_hs6_code_with_search_and_without_a_match(
    respx_mock: respx.MockRouter,
) -> None:
    """The heading 0201 is the three codes the README names; with ``search`` the two
    filters narrow together; a prefix or a full code no packaged code starts with, a
    chapter the list lacks (``"99"``) or a code it does not list (``"020119"``), is an
    empty list, not an error, and ``meta.request`` records it."""
    heading = tasks.list_hs6_commodities(hs6_code="0201").data
    assert [c.hs6_code for c in heading] == ["020110", "020120", "020130"]
    assert heading == tasks.list_hs6_commodities(search="0201").data
    wheat = tasks.list_hs6_commodities(search="wheat", hs6_code="1001")
    assert [c.hs6_code for c in wheat.data] == [
        "100110",
        "100111",
        "100119",
        "100190",
        "100191",
        "100199",
    ]
    assert wheat.meta.request == {"search": "wheat", "hs6_code": "1001"}
    for nothing in ("99", "020119", "000000"):
        empty = tasks.list_hs6_commodities(hs6_code=nothing)
        assert empty.data == [], nothing
        assert empty.meta.request == {"hs6_code": nothing}
    assert not respx_mock.calls


@pytest.mark.parametrize("hs6_code", ["", "0304441", "03.04", " 03", "ab", 3])
def test_list_hs6_commodities_refuses_an_hs6_code_that_is_not_digits(
    respx_mock: respx.MockRouter, hs6_code: object
) -> None:
    with pytest.raises(InvalidRequestError, match="hs6_code must be 1 to 6 digits as text") as info:
        tasks.list_hs6_commodities(hs6_code=hs6_code)  # type: ignore[arg-type]
    assert info.value.message.endswith(
        "search finds the codes by name or description, e.g. 'wheat'."
    ), "the tool's own search, not the tool itself"
    assert "list_hs6_commodities" not in info.value.message
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_hs6_commodities_over_mcp_are_cut_with_a_note_naming_the_filters(
    respx_mock: respx.MockRouter,
) -> None:
    """2,909 codes keep the default bounds, 200 rows or 64 KB, with a note naming
    ``search`` and ``hs6_code``, the two filters the tool has, and a paged cap: the list is
    packaged, so ``offset`` answers the next rows without a request (sdk-core ADR-0047,
    ADR-0061, decision 9); a search or a chapter comes back whole."""
    payload = await mcp_call(server, "usda_gats_list_hs6_commodities", {})
    shown = len(payload["data"])
    assert 0 < shown <= CAP
    assert payload["note"] == (
        f"showing {shown} of 2909 rows (cap: 200 rows or 65536 bytes); {HS6_NOTE}; "
        f"continue with offset={shown}"
    )
    assert payload["data"][0]["hs6_code"] == "010110"
    after = await mcp_call(server, "usda_gats_list_hs6_commodities", {"offset": shown})
    more = len(after["data"])
    assert after["note"].startswith(f"showing rows {shown + 1} to {shown + more} of 2909")
    assert after["data"][0] != payload["data"][-1]
    wheat = await mcp_call(server, "usda_gats_list_hs6_commodities", {"search": "wheat"})
    assert len(wheat["data"]) == 15
    assert "note" not in wheat
    chapter = await mcp_call(server, "usda_gats_list_hs6_commodities", {"hs6_code": "02"})
    assert len(chapter["data"]) == 81
    assert "note" not in chapter
    assert chapter["meta"]["request"] == {"hs6_code": "02"}
    assert not respx_mock.calls


def test_units_name_the_ids_of_the_enum(respx_mock: respx.MockRouter) -> None:
    units = tasks.list_units_of_measure().data
    assert units[47] == UnitOfMeasure(
        unit_of_measure_id=47,
        unit_of_measure_code="KG",
        unit_of_measure_name="Kilograms",
        unit_of_measure_description="Kilograms",
    )
    assert units[47].unit_of_measure_id == UnitOfMeasureId.KILOGRAMS
    assert [u.unit_of_measure_id for u in units] == [m.value for m in UnitOfMeasureId]
    crates = [u.unit_of_measure_id for u in units if u.unit_of_measure_code == "CRT"]
    assert crates == [UnitOfMeasureId.CRATES_33, UnitOfMeasureId.CRATES_105]
    assert not respx_mock.calls


def test_customs_districts(respx_mock: respx.MockRouter) -> None:
    districts = tasks.list_customs_districts().data
    by_id = {d.customs_district_id: d for d in districts}
    assert by_id[10] == CustomsDistrict(
        customs_district_id=10,
        customs_district_name="NEW YORK, N.Y.",
        customs_district_region_code="EC",
        customs_district_region_name="EAST COAST DISTRICTS",
    )
    assert [d.customs_district_id for d in districts][:3] == [0, 1, 2]
    assert not respx_mock.calls


def test_list_commodities_fetches_live_once_and_answers_from_the_kept_list(
    replay_fixture: ReplayFixture,
) -> None:
    """One request for the HS10 list, which is kept for a day: the second call, with a
    filter, sends nothing, and its ``retrieved_at`` is when the list was read, the time the
    cache stored the same answer at."""
    route = replay_fixture("get_commodities", "all")
    every = tasks.list_commodities()
    assert route.call_count == 1, "the first call went to the wire"
    assert len(every.data) == 24936
    assert Counter(c.product_type for c in every.data) == {
        "X": 5919,
        "M": 14469,
        "T": 2704,
        "B": 1844,
    }
    assert every.meta.endpoint == "GATSData_GetCommodities"
    assert every.meta.request == {}
    assert (every.meta.vintage, every.meta.published_at, every.meta.total) == (None, None, None)
    swine = tasks.list_commodities(search="swine")
    assert route.call_count == 1, "the second call is answered from the kept list"
    assert sent_urls(route) == [COMMODITIES_URL]
    entry = cache.get(cache_key("GET", httpx.URL(COMMODITIES_URL)))
    assert entry is not None
    assert swine.meta.retrieved_at == datetime.fromtimestamp(entry.stored_at, UTC)
    assert len(swine.data) == 91
    assert swine.meta.request == {"search": "swine"}


def test_list_commodities_filters(replay_fixture: ReplayFixture) -> None:
    """``search`` on the name and the description, ``hs10_code`` a prefix of the code,
    ``product_type`` exact; together they narrow, after the one request."""
    route = replay_fixture("get_commodities", "all")
    assert len(tasks.list_commodities(search="wheat").data) == 168
    assert (
        tasks.list_commodities(search="WHEAT").data == tasks.list_commodities(search="wheat").data
    )
    fillets = tasks.list_commodities(hs10_code="0304")
    assert len(fillets.data) == 548
    assert all(c.hs10_code.startswith("0304") for c in fillets.data)
    exports = tasks.list_commodities(hs10_code="0304", product_type="X")
    assert len(exports.data) == 114
    both = tasks.list_commodities(search="fish fillets", hs10_code="0304", product_type="X")
    assert len(both.data) == 24
    assert both.meta.request == {
        "search": "fish fillets",
        "hs10_code": "0304",
        "product_type": "X",
    }
    swine = tasks.list_commodities(hs10_code="0103910000")
    assert [(c.product_type, c.start_date) for c in swine.data] == [
        ("M", "198901"),
        ("X", "198901"),
    ]
    padded = tasks.list_commodities(hs10_code="0011010")
    assert [(c.hs10_code, c.product_type) for c in padded.data] == [("0011010   ", "B")]
    assert tasks.list_commodities(hs10_code="0011010000").data == [], (
        "a padded code is seven digits"
    )
    assert len(tasks.list_commodities(product_type="X").data) == 5919
    secretions = tasks.list_commodities(search="secretions").data
    assert [(c.hs10_code, c.product_type) for c in secretions] == [
        ("0510004020", "M"),
        ("3001200000", "M"),
        ("3001200000", "X"),
    ], "upstream text the fixture's key grep matches"
    assert route.call_count == 1


def _entry_time(url: str = COMMODITIES_URL) -> datetime:
    """When the cache stored the list of ``url``, the HS10 list's by default, the time its first
    read reported."""
    entry = cache.get(cache_key("GET", httpx.URL(url)))
    assert entry is not None
    return datetime.fromtimestamp(entry.stored_at, UTC)


def _read_ago(
    monkeypatch: pytest.MonkeyPatch, seconds: float, call: Callable[[], object]
) -> datetime:
    """Run ``call`` as if it ran ``seconds`` ago, and return that time.

    Core's client stamps an answer with ``time.time()``, which is ``seconds`` slow here, while
    the cache and the keep hold the clock itself since they were built.
    """
    clock = time.time
    with monkeypatch.context() as patched:
        patched.setattr(time, "time", lambda: clock() - seconds)
        then = datetime.fromtimestamp(time.time(), UTC)
        call()
    return then


@pytest.mark.parametrize(
    ("product_type", "closest"),
    [
        ("x", "Did you mean X? "),
        ("XM", "Did you mean X, M? "),
        ("R", ""),
        ("", ""),
    ],
    ids=["another_case", "two_types", "none_close", "empty"],
)
def test_a_product_type_no_record_carries_is_refused_as_a_code_the_live_list_lacks(
    replay_fixture: ReplayFixture, product_type: str, closest: str
) -> None:
    """The recorded HS10 list carries four product types, ``B``, ``X``, ``M`` and ``T``,
    which upstream documents nowhere, so the list itself says which a record carries: a
    product type none carries, compared as upstream writes it, is refused once the list was
    read, where it would keep no record (https://github.com/xippios/sdk-usda-gats/issues/31).
    The refusal is core's for a code that upstream's own list lacks: it names the list as
    upstream serves it, the day it was read, what was sent and the closest types, no packaged
    list and none out of date (conventions §5; sdk-core ADR-0074, decision 2), and then every
    type the records carry."""
    route = replay_fixture("get_commodities", "all")
    with pytest.raises(InvalidRequestError) as info:
        tasks.list_commodities(product_type=product_type)
    assert info.value.message == (
        f"{product_type!r} is not a product_type in the commodities list as upstream serves it "
        f"(read {_entry_time():%Y-%m-%d}). The list was read and nothing else was sent. {closest}"
        "The list's 24,936 records carry the product types 'B', 'X', 'M' and 'T', in the order "
        "it first holds them, compared exactly as upstream writes them, so any other would keep "
        "no record, and the package refuses it."
    )
    assert isinstance(info.value, UnknownCode)
    assert (info.value.param, info.value.value) == ("product_type", product_type)
    assert info.value.fetched == _entry_time(), "when the list was read"
    assert info.value.source == "usda-gats"
    assert route.call_count == 1
    assert len(tasks.list_commodities(product_type="T").data) == 2704
    assert route.call_count == 1, "the next call from the kept list"


def test_a_product_type_refused_from_the_kept_list_names_the_day_it_was_read(
    replay_fixture: ReplayFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A list kept from an earlier call answers for a product type without a request, so the
    refusal says that nothing was sent, and the day it names is the day of that earlier read,
    here ten minutes short of a day ago, not the day of the refused call (conventions §5;
    sdk-core ADR-0074, decision 2)."""
    route = replay_fixture("get_commodities", "all")
    read = _read_ago(monkeypatch, COMMODITIES_TTL - 600, tasks.list_commodities)
    with pytest.raises(UnknownCode) as info:
        tasks.list_commodities(product_type="x")
    assert info.value.message.startswith(
        "'x' is not a product_type in the commodities list as upstream serves it (read "
        f"{info.value.fetched:%Y-%m-%d}). Nothing was sent. Did you mean X? The list's 24,936 "
    )
    assert info.value.fetched == _entry_time(), "the read that brought the list"
    assert_time_between(_entry_time(), read, read + timedelta(minutes=5))
    assert route.call_count == 1


@pytest.mark.parametrize(
    ("count", "named"),
    [
        (20, ", ".join(f"'T{n:02d}'" for n in range(19)) + " and 'T19'"),
        (25, ", ".join(f"'T{n:02d}'" for n in range(20)) + " and 5 more"),
    ],
    ids=["20-named-whole", "25-cut-at-20"],
)
def test_a_product_type_refusal_names_at_most_20_types_and_how_many_more(
    count: int, named: str
) -> None:
    """Upstream fixes no number of product types, so the refusal names the first 20 that the
    records carry, in the order the list first holds them, and then how many more
    (conventions §5): 20 types are named whole, and 25 give the first 20 and ``and 5 more``.
    Each record is an input of the test, not an answer from USDA FAS Global Agricultural
    Trade System."""
    commodities = [
        Commodity.model_validate(
            {
                "hS10Code": "0101210010",
                "startDate": "201201",
                "endDtate": None,
                "productType": product_type,
                "commodityName": "HORSES",
                "commodityDescription": None,
                "isAgCommodity": True,
                "censusUOMId1": 0,
                "censusUOMId2": 0,
                "fasConvertedUOMId": 0,
                "fasNonConvertedUOMId": 0,
            }
        )
        for product_type in [f"T{n:02d}" for n in range(count)]
    ]
    listed = Answer(commodities, datetime(2026, 12, 28, 23, 59, tzinfo=UTC))
    with pytest.raises(UnknownCode) as info:
        tasks._carried("x", listed, sent="Nothing was sent.")
    assert info.value.message == (
        "'x' is not a product_type in the commodities list as upstream serves it (read "
        f"2026-12-28). Nothing was sent. The list's {count} records carry the product types "
        f"{named}, in the order it first holds them, compared exactly as upstream writes them, "
        "so any other would keep no record, and the package refuses it."
    )


def test_a_product_type_that_is_no_text_is_refused_before_the_request(
    respx_mock: respx.MockRouter,
) -> None:
    with pytest.raises(InvalidRequestError) as info:
        tasks.list_commodities(product_type=1)  # type: ignore[arg-type]
    assert info.value.message == (
        "product_type must be text, a product type as the HS10 list writes it, such as 'X' "
        "(exports) or 'M' (imports), got 1. Nothing was sent."
    )
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_a_product_type_no_record_carries_is_an_error_over_mcp(
    replay_fixture: ReplayFixture,
) -> None:
    route = replay_fixture("get_commodities", "all")
    with pytest.raises(
        AssertionError, match="error: UnknownCode: 'x' is not a product_type in the commodities"
    ):
        await mcp_call(server, "usda_gats_list_commodities", {"product_type": "x"})
    assert route.call_count == 1


def _same(first: list[Commodity], second: list[Commodity]) -> bool:
    """Whether two lists hold the same records, the very objects that one parse built."""
    return len(first) == len(second) and all(a is b for a, b in zip(first, second, strict=True))


def test_list_commodities_parses_the_list_once_while_it_is_kept(
    replay_fixture: ReplayFixture,
) -> None:
    """The recorded HS10 list, one request: every search while the list is kept selects from
    the records that the first call parsed, the same objects, and ``meta.retrieved_at`` is
    when that call read them. The kept list does not hang on the cache's entry: once the
    entry is gone, here cleared as the cache evicts one beyond its bytes, the list still
    answers, where it was fetched and parsed again (sdk-core ADR-0075)."""
    route = replay_fixture("get_commodities", "all")
    before = datetime.now(UTC)
    every = tasks.list_commodities()
    assert_time_between(every.meta.retrieved_at, before, datetime.now(UTC))
    wheat = tasks.list_commodities(search="wheat")
    fillets = tasks.list_commodities(hs10_code="0304")
    again = tasks.list_commodities()
    assert _same(again.data, every.data), "parsed once"
    assert {id(c) for c in wheat.data} <= {id(c) for c in every.data}
    assert (len(wheat.data), len(fillets.data)) == (168, 548)
    assert every.meta.retrieved_at == _entry_time(), "the cache holds the same answer"
    cache.clear()
    kept = tasks.list_commodities()
    assert route.call_count == 1, "the kept list answers without the cache's entry"
    assert _same(kept.data, every.data)
    for result in (wheat, fillets, again, kept):
        assert result.meta.retrieved_at == every.meta.retrieved_at, "when the list was read"
    assert sent_urls(route) == [COMMODITIES_URL]


@pytest.mark.parametrize(
    ("ago", "requests"),
    [(COMMODITIES_TTL - 600, 1), (COMMODITIES_TTL + 600, 2)],
    ids=["within_the_day", "after_the_day"],
)
def test_the_kept_list_answers_for_a_day_and_is_then_read_again(
    respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, ago: float, requests: int
) -> None:
    """NOT RECORDED as such: the first answer is the recorded list served in memory, the
    second the recorded list's first record alone, changed in memory as a stand-in for a
    list upstream changed (conventions §10, kinds 3 and 4). A list read ten minutes short of
    a day ago answers without a request, and one read ten minutes longer ago is asked for
    again: the new list takes its place, and the next call answers from it."""
    body = load_fixture(COMMODITIES_FIXTURE).response.body
    assert isinstance(body, str)
    first_record = json.loads(body)[:1]
    route = respx_mock.get(COMMODITIES_URL).mock(
        side_effect=[
            httpx.Response(200, content=body.encode("utf-8")),
            httpx.Response(200, json=first_record),
        ]
    )
    read = _read_ago(monkeypatch, ago, tasks.list_commodities)
    answer = tasks.list_commodities()
    hit = tasks.list_commodities()
    assert route.call_count == requests
    assert len(answer.data) == (24936 if requests == 1 else 1)
    assert _same(hit.data, answer.data)
    assert hit.meta.retrieved_at == answer.meta.retrieved_at
    asked = read if requests == 1 else read + timedelta(seconds=ago)
    assert_time_between(answer.meta.retrieved_at, asked, asked + timedelta(minutes=5))


def test_a_list_over_the_cache_s_bound_is_kept_all_the_same(respx_mock: respx.MockRouter) -> None:
    """NOT RECORDED: the recorded list's first record followed by white space past the
    cache's 16 MiB, changed in memory for a list that grew past the bound (conventions §10,
    kind 4). The cache stores no such body, and the parsed list is kept beside it, so the
    second call sends nothing, where each call fetched and parsed the list."""
    body = load_fixture(COMMODITIES_FIXTURE).response.body
    assert isinstance(body, str)
    grown = json.dumps(json.loads(body)[:1]).encode("utf-8") + b" " * CACHE_MAX_BYTES
    route = respx_mock.get(COMMODITIES_URL).mock(return_value=httpx.Response(200, content=grown))
    first = tasks.list_commodities()
    again = tasks.list_commodities()
    assert len(cache) == 0, "the cache stored no body of that size"
    assert route.call_count == 1
    assert len(first.data) == 1
    assert _same(again.data, first.data)
    assert again.meta.retrieved_at == first.meta.retrieved_at


def test_a_list_that_fails_the_model_is_asked_for_again(respx_mock: respx.MockRouter) -> None:
    """NOT RECORDED as such: a 200 of JSON that is no list of commodities, a body of no shape
    GATS sends, and then the recorded list served in memory (conventions §10, kinds 5 and 3).
    The list that fails the model is neither cached nor kept, so the next call asks again and
    answers, where the cache repeated the error for the rest of the day
    (https://github.com/xippios/sdk-usda-gats/issues/44#issuecomment-7047434511)."""
    body = load_fixture(COMMODITIES_FIXTURE).response.body
    assert isinstance(body, str)
    route = respx_mock.get(COMMODITIES_URL).mock(
        side_effect=[
            httpx.Response(200, json={"message": "maintenance"}),
            httpx.Response(200, content=body.encode("utf-8")),
        ]
    )
    with pytest.raises(ValidationError, match="Input should be a valid list"):
        tasks.list_commodities()
    assert len(tasks.list_commodities().data) == 24936
    assert route.call_count == 2


def test_list_commodities_checks_hs10_code_before_the_request(
    respx_mock: respx.MockRouter,
) -> None:
    with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits"):
        tasks.list_commodities(hs10_code="03.04")
    assert not respx_mock.calls


@pytest.mark.anyio
async def test_commodities_over_mcp_are_cut_with_a_note_naming_the_filters(
    replay_fixture: ReplayFixture,
) -> None:
    """24,936 records keep the default bounds with a note naming the three filters and a
    paged cap, since the client's cache holds the list for a day (sdk-core ADR-0047,
    ADR-0061, decision 9): ``offset`` answers the next rows from the kept list, and a narrow
    query comes back whole, from the kept list too."""
    route = replay_fixture("get_commodities", "all")
    payload = await mcp_call(server, "usda_gats_list_commodities", {})
    shown = len(payload["data"])
    assert 0 < shown <= CAP
    assert payload["note"] == (
        f"showing {shown} of 24936 rows (cap: 200 rows or 65536 bytes); {COMMODITIES_NOTE}; "
        f"continue with offset={shown}"
    )
    after = await mcp_call(server, "usda_gats_list_commodities", {"offset": shown})
    assert after["note"].startswith(f"showing rows {shown + 1} to ")
    assert payload["data"][0]["hs10_code"] == "0011010   ", "kept as sent"
    assert payload["meta"]["vintage"] is None
    narrow = await mcp_call(
        server,
        "usda_gats_list_commodities",
        {"search": "fish fillets", "hs10_code": "0304", "product_type": "X"},
    )
    assert len(narrow["data"]) == 24
    assert "note" not in narrow
    assert route.call_count == 1


def test_list_routes_over_http(replay_fixture: ReplayFixture) -> None:
    """The cap is the MCP server's; HTTP answers every record."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    replay_fixture("get_commodities", "all")
    app = FastAPI()
    app.include_router(router)
    http = TestClient(app)
    countries = http.get("/usda-gats/list_countries")
    assert countries.status_code == 200, countries.text
    assert len(countries.json()["data"]) == 322
    east_asia = http.get("/usda-gats/list_countries", params={"region_code": "R40"}).json()
    assert len(east_asia["data"]) == 9
    assert east_asia["meta"]["vintage"] is None
    assert datetime.fromisoformat(east_asia["meta"]["retrieved_at"]) == _fetched("countries")
    hs6 = http.get("/usda-gats/list_hs6_commodities").json()
    assert len(hs6["data"]) == 2909
    heading = http.get("/usda-gats/list_hs6_commodities", params={"hs6_code": "0201"}).json()
    assert [row["hs6_code"] for row in heading["data"]] == ["020110", "020120", "020130"]
    fillets = http.get(
        "/usda-gats/list_commodities", params={"hs10_code": "0304", "product_type": "X"}
    ).json()
    assert len(fillets["data"]) == 114
    rejected = http.get("/usda-gats/list_commodities", params={"hs10_code": "03.04"})
    assert rejected.status_code == 422
    unknown = http.get("/usda-gats/list_commodities", params={"product_type": "x"})
    assert (unknown.status_code, unknown.json()["title"]) == (422, "UnknownCode")


# origin="upstream": GATS's own lists, each one request and kept a day (sdk-core ADR-0074)

OWN = {task: f"{BASE_URL}/api/gats/{name}" for task, name, *_ in LISTS}
"""Each of the five list tasks to the URL of GATS's own list, named as the packaged file is."""
NEWER: dict[str, tuple[str, object, str]] = {
    "list_regions": ("region_code", "R77", "Region Added Since"),
    "list_countries": ("country_code", "Q9", "Country Added Since"),
    "list_hs6_commodities": ("hs6_code", "020140", "Code Added Since"),
    "list_units_of_measure": ("unit_of_measure_id", 108, "Unit Added Since"),
    "list_customs_districts": ("customs_district_id", 62, "DISTRICT ADDED SINCE"),
}
"""Each task to the code field of its records and the code, with its name, that ``newer_lists`` of
``conftest.py`` adds to GATS's list, which the packaged list lacks."""
NEWER_REGION, NEWER_COUNTRY = "R77", "Q9"
DAY = 86_400.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("task", "name", "wrapper", "endpoint", "count"),
    [(task, name, wrapper, endpoint, count) for task, name, wrapper, endpoint, count, _ in LISTS],
    ids=IDS,
)
async def test_a_list_answers_gats_s_own_list_on_request(
    replay_fixture: ReplayFixture, task: str, name: str, wrapper: str, endpoint: str, count: int
) -> None:
    """One request for the list, its records unchanged, and a ``meta`` of that read:
    ``retrieved_at`` is when GATS's list was read, the time the cache stored it at, and
    ``request`` says which list answered, while the codes of the records are named as in the
    packaged answer (conventions §4; sdk-core ADR-0074, decision 5)."""
    route = replay_fixture(wrapper, "all")
    result = await getattr(tasks, f"{task}_async")(origin="upstream")
    assert sent_urls(route) == [OWN[task]]
    packaged = await getattr(tasks, f"{task}_async")()
    assert result.data == packaged.data, "the recorded records, as the package holds them"
    assert len(result.data) == count
    assert result.meta.retrieved_at == _entry_time(OWN[task]), "when GATS's list was read"
    assert result.meta.retrieved_at > _fetched(name)
    assert (result.meta.source, result.meta.endpoint) == ("usda-gats", endpoint)
    assert (result.meta.vintage, result.meta.published_at, result.meta.total) == (None, None, None)
    assert result.meta.request == {"origin": "upstream"}
    assert result.meta.names == packaged.meta.names
    assert result.meta.notes == []


@pytest.mark.parametrize(
    ("ago", "requests"), [(DAY - 600, 1), (DAY + 600, 2)], ids=["within_the_day", "after_the_day"]
)
@pytest.mark.parametrize(
    ("task", "wrapper"), [(task, wrapper) for task, _, wrapper, *_ in LISTS], ids=IDS
)
def test_gats_s_own_list_is_kept_a_day(
    replay_fixture: ReplayFixture,
    monkeypatch: pytest.MonkeyPatch,
    task: str,
    wrapper: str,
    ago: float,
    requests: int,
) -> None:
    """A list read ten minutes short of a day ago answers without a request and carries the time
    of that read, and one read ten minutes longer ago is read again (sdk-core ADR-0074,
    decision 5)."""
    route = replay_fixture(wrapper, "all")
    call = getattr(tasks, task)
    _read_ago(monkeypatch, ago, lambda: call(origin="upstream"))
    answer = call(origin="upstream")
    assert route.call_count == requests
    assert answer.meta.retrieved_at == _entry_time(OWN[task])
    age = datetime.now(UTC) - answer.meta.retrieved_at
    assert (age > timedelta(hours=23)) is (requests == 1), "the time of the read that it gives"
    assert call(origin="upstream") == answer
    assert route.call_count == requests


@pytest.mark.anyio
@pytest.mark.parametrize("task", IDS)
async def test_the_packaged_list_is_the_default_and_needs_no_key(
    respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, task: str
) -> None:
    """``origin="packaged"`` is the call without ``origin``, its ``meta`` included, and answers
    without the key's variable (sdk-core ADR-0074, decision 5)."""
    monkeypatch.delenv(API_KEY_ENV)
    for function in (getattr(tasks, task), getattr(tasks, f"{task}_async")):
        assert inspect.signature(function).parameters["origin"].default == "packaged"
    call = getattr(tasks, f"{task}_async")
    assert await call(origin="packaged") == await call()
    assert not respx_mock.calls


@pytest.mark.parametrize("origin", ["live", "Upstream", "", None, True, ["upstream"]])
@pytest.mark.parametrize("task", IDS)
def test_an_origin_of_another_value_is_refused_before_any_request(
    respx_mock: respx.MockRouter, task: str, origin: object
) -> None:
    """The refusal names the two values and says that nothing was sent (conventions §5)."""
    with pytest.raises(InvalidRequestError) as info:
        getattr(tasks, task)(origin=origin)
    assert info.value.message == (
        "origin must be 'packaged' (the list shipped with this version) or 'upstream' (GATS's own "
        f"list), got {origin!r}. Nothing was sent."
    )
    assert info.value.source == "usda-gats"
    assert not respx_mock.calls


@pytest.mark.parametrize("task", IDS)
def test_a_code_that_gats_added_is_listed_from_its_own_list_alone(
    newer_lists: respx.Route, task: str
) -> None:
    """``origin="upstream"`` shows the newer code, last as GATS's list holds it, and the packaged
    list answers as before while GATS's own is kept."""
    field, code, _ = NEWER[task]
    call = getattr(tasks, task)
    packaged = call()
    own = call(origin="upstream")
    assert sent_urls(newer_lists) == [OWN[task]]
    assert getattr(own.data[-1], field) == code
    assert own.data[:-1] == packaged.data
    assert call() == packaged
    assert newer_lists.call_count == 1


def test_the_filters_select_from_the_list_that_origin_names(newer_lists: respx.Route) -> None:
    """``search`` and ``hs6_code`` keep the records of GATS's own list, and ``meta.request`` holds
    them beside ``origin``."""
    country = tasks.list_countries(search="added since", origin="upstream")
    assert [c.country_code for c in country.data] == [NEWER_COUNTRY]
    assert country.meta.request == {"search": "added since", "origin": "upstream"}
    assert tasks.list_countries(search="added since").data == []
    heading = tasks.list_hs6_commodities(hs6_code="0201", search="since", origin="upstream")
    assert [c.hs6_code for c in heading.data] == ["020140"]
    assert heading.meta.request == {"hs6_code": "0201", "search": "since", "origin": "upstream"}
    assert sent_urls(newer_lists) == [OWN["list_countries"], OWN["list_hs6_commodities"]]


def test_a_region_and_a_parent_that_the_packaged_lists_hold_start_no_look_up(
    newer_lists: respx.Route,
) -> None:
    """One request, the countries themselves (sdk-core ADR-0074, decision 1)."""
    filters = {"region_code": "R70", "country_parent_code": "AS"}
    australia = tasks.list_countries(**filters, origin="upstream")
    assert australia.data == tasks.list_countries(**filters, origin="packaged").data
    assert australia.meta.request == {**filters, "origin": "upstream"}
    assert australia.meta.names == {
        "region_code": {"R70": "Oceania"},
        "country_parent_code": {"AS": "Australia"},
    }
    assert sent_urls(newer_lists) == [OWN["list_countries"]]


@pytest.mark.parametrize(
    ("filters", "sent"),
    [
        ({"region_code": NEWER_REGION}, ["list_regions", "list_countries"]),
        ({"country_parent_code": NEWER_COUNTRY}, ["list_countries"]),
        (
            {"region_code": NEWER_REGION, "country_parent_code": NEWER_COUNTRY},
            ["list_regions", "list_countries"],
        ),
    ],
    ids=["region", "parent", "both"],
)
def test_countries_of_a_region_or_a_parent_that_gats_added(
    newer_lists: respx.Route, filters: dict[str, str], sent: list[str]
) -> None:
    """The region is looked up first, in GATS's own list of regions, and the parent in the list
    of countries that then answers, so the call sends the 2 requests that the description states
    at most. ``meta.names`` names the code asked for by GATS's own list, and a second call finds
    both lists kept (sdk-core ADR-0074, decisions 1, 4 and 5)."""
    names = {"region_code": "Region Added Since", "country_parent_code": "Country Added Since"}
    result = tasks.list_countries(**filters, origin="upstream")
    assert sent_urls(newer_lists) == [OWN[task] for task in sent]
    assert [c.country_code for c in result.data] == [NEWER_COUNTRY]
    assert result.meta.endpoint == "GATSData_GetCountries"
    assert result.meta.retrieved_at == _entry_time(OWN["list_countries"])
    assert result.meta.request == {**filters, "origin": "upstream"}
    for param, code in filters.items():
        assert result.meta.names[param] == {code: names[param]}
    again = tasks.list_countries(**filters, origin="upstream")
    assert again == result
    assert newer_lists.call_count == len(sent)


@pytest.mark.parametrize("origin", ["packaged", "upstream"])
def test_an_answer_without_a_country_names_the_region_it_was_asked_for(
    newer_lists: respx.Route, origin: str
) -> None:
    """No row names the region here, so the task does (sdk-core ADR-0067, decision 3), a newer
    one by GATS's own list (sdk-core ADR-0074, decision 4)."""
    region = {"packaged": "R05", "upstream": NEWER_REGION}[origin]
    name = {"packaged": "North America", "upstream": "Region Added Since"}[origin]
    empty = tasks.list_countries(region_code=region, search="atlantis", origin=origin)  # type: ignore[arg-type]
    assert empty.data == []
    assert empty.meta.names == {"region_code": {region: name}}
    assert newer_lists.call_count == {"packaged": 0, "upstream": 2}[origin]


def test_newer_codes_of_a_row_alone_are_noted_and_not_looked_up(
    newer_lists: respx.Route,
) -> None:
    """The whole list of countries costs one request: the region and the parent of a row start no
    look-up, so the two that the packaged lists lack are left out of ``meta.names`` and noted,
    though another call looked the region up (sdk-core ADR-0074, decision 4)."""
    assert tasks.list_regions(origin="upstream").data[-1].region_code == NEWER_REGION
    every = tasks.list_countries(origin="upstream")
    assert sent_urls(newer_lists) == [OWN["list_regions"], OWN["list_countries"]]
    assert (len(every.data), every.data[-1].region_code) == (323, NEWER_REGION)
    assert len(every.meta.names["region_code"]) == 15, "the regions that the packaged list names"
    assert NEWER_COUNTRY not in every.meta.names["country_parent_code"]
    noted = {
        field: note
        for field in ("region_code", "country_parent_code")
        for note in every.meta.notes
        if field in note
    }
    assert len(every.meta.notes) == len(noted) == 2
    assert NEWER_REGION in noted["region_code"]
    assert NEWER_COUNTRY in noted["country_parent_code"]


@pytest.mark.parametrize(
    ("filters", "opening", "said", "closing", "sent"),
    [
        (
            {"region_code": "R78"},
            "'R78' is not a region_code in the regions list as upstream serves it (read {day}). ",
            "The list was read and nothing else was sent. Did you mean R77 (Region Added Since)",
            REGION_REASON,
            ["list_regions"],
        ),
        (
            {"region_code": "Atlantis"},
            "'Atlantis' is not a region_code in the regions list as upstream serves it (read "
            "{day}). ",
            f"The list was read and nothing else was sent. {REGIONS_TASK} lists them. ",
            REGION_REASON,
            ["list_regions"],
        ),
        (
            {"country_parent_code": "q9"},
            "'q9' is not a country_parent_code in the countries list as upstream serves it (read "
            "{day}). ",
            "The list was read and nothing else was sent. Did you mean Q9 (Country Added Since)",
            PARENT_REASON,
            ["list_countries"],
        ),
        (
            {"region_code": NEWER_REGION, "country_parent_code": "q9"},
            "'q9' is not a country_parent_code in the countries list as upstream serves it (read "
            "{day}). ",
            "Upstream's regions and countries lists were read and nothing else was sent. Did you "
            "mean Q9 (Country Added Since)",
            PARENT_REASON,
            ["list_regions", "list_countries"],
        ),
    ],
    ids=["region", "region_without_a_close_one", "parent", "parent_after_a_newer_region"],
)
def test_a_region_or_a_parent_that_gats_s_own_list_lacks_too_is_refused(
    newer_lists: respx.Route,
    filters: dict[str, str],
    opening: str,
    said: str,
    closing: str,
    sent: list[str],
) -> None:
    """The refusal names GATS's list and the day it was read, says what was sent and names the
    closest codes of that list, a newer one first, and a region is refused before the countries
    are requested. It names no packaged list and no ``origin``, since GATS's own was read
    (sdk-core ADR-0074, decision 2)."""
    with pytest.raises(UnknownCode) as info:
        tasks.list_countries(**filters, origin="upstream")
    fetched = info.value.fetched
    assert fetched == _entry_time(OWN[sent[-1]])
    message = info.value.message
    assert message.startswith(opening.format(day=f"{fetched:%Y-%m-%d}") + said)
    assert message.endswith(closing)
    assert "packaged" not in message
    assert "origin" not in message
    assert info.value.source == "usda-gats"
    assert sent_urls(newer_lists) == [OWN[task] for task in sent]


@pytest.mark.parametrize(
    ("bad", "words"),
    [
        ({"origin": "live"}, "origin must be 'packaged'"),
        ({"search": 2}, "search must be text, got 2"),
        ({"region_code": 77}, REGION_AS_TEXT),
        ({"region_code": [NEWER_REGION]}, REGION_AS_TEXT),
        ({"country_parent_code": 9}, "country_parent_code must be a two-character GATS country"),
        ({"country_parent_code": "CHN"}, "It is an ISO or GENC code"),
    ],
    ids=["origin", "search", "region_type", "region_list", "parent_type", "parent_iso"],
)
def test_a_bad_argument_beside_a_newer_region_or_parent_sends_no_request(
    newer_lists: respx.Route, bad: dict[str, object], words: str
) -> None:
    """Every check that sends nothing comes before the first look-up, so that its refusal says
    truly that nothing was sent (conventions §5; sdk-core ADR-0074)."""
    newer = {"region_code": NEWER_REGION, "country_parent_code": NEWER_COUNTRY}
    with pytest.raises(InvalidRequestError, match=re.escape(words)) as info:
        tasks.list_countries(**{**newer, "origin": "upstream", **bad})  # type: ignore[arg-type]
    assert "Nothing was sent." in info.value.message
    assert NEWER_BY_ORIGIN not in info.value.message
    assert not newer_lists.calls


@pytest.mark.parametrize(
    "bad",
    [{"search": 2}, {"hs6_code": "03.04"}, {"origin": "live"}],
    ids=["search", "hs6", "origin"],
)
def test_a_bad_filter_of_the_hs6_codes_sends_no_request_for_gats_s_own_list(
    newer_lists: respx.Route, bad: dict[str, object]
) -> None:
    with pytest.raises(InvalidRequestError, match=r"Nothing was sent\."):
        tasks.list_hs6_commodities(**{"origin": "upstream", **bad})  # type: ignore[arg-type]
    assert not newer_lists.calls


@pytest.mark.parametrize(
    ("filters", "listed"),
    [
        ({"region_code": NEWER_REGION}, "regions"),
        ({"country_parent_code": NEWER_COUNTRY}, "countries"),
    ],
    ids=["region", "parent"],
)
def test_the_packaged_lists_refuse_as_before_beside_gats_s_own(
    newer_lists: respx.Route, filters: dict[str, str], listed: str
) -> None:
    """Once GATS's own lists are kept, a call under ``packaged`` still refuses the newer code by
    core's synchronous check, sends nothing and names the way to look the code up (sdk-core
    ADR-0074, decision 3)."""
    assert tasks.list_countries(**filters, origin="upstream").data
    sent = newer_lists.call_count
    with pytest.raises(UnknownCode, match=f"in the packaged {listed} list") as info:
        tasks.list_countries(**filters)  # type: ignore[arg-type]
    assert info.value.fetched == _fetched(listed)
    assert "Nothing was sent." in info.value.message
    assert NEWER_BY_ORIGIN in info.value.message
    assert newer_lists.call_count == sent


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("task", "wrapper"), [(task, wrapper) for task, _, wrapper, *_ in LISTS], ids=IDS
)
async def test_gats_s_own_list_reaches_an_agent_as_the_packaged_one_does(
    replay_fixture: ReplayFixture, task: str, wrapper: str
) -> None:
    """The tool's schema names the two values and the default, and the answer is cut, or not, as
    the packaged one is, with the same note."""
    route = replay_fixture(wrapper, "all")
    tool = f"usda_gats_{task}"
    tools = {listed.name: listed for listed in await server.list_tools()}
    schema = tools[tool].input_schema["properties"]["origin"]
    assert (schema["enum"], schema["default"]) == (["packaged", "upstream"], "packaged")
    packaged = await mcp_call(server, tool, {})
    assert not route.calls
    payload = await mcp_call(server, tool, {"origin": "upstream"})
    assert payload["data"] == packaged["data"]
    assert payload.get("note") == packaged.get("note")
    assert ("note" in payload) is (task not in WHOLE)
    assert payload["meta"]["request"] == {"origin": "upstream"}
    assert route.call_count == 1


@pytest.mark.anyio
async def test_the_next_hs6_rows_of_gats_s_own_list_come_from_the_cache(
    newer_lists: respx.Route,
) -> None:
    """The tool pages, since the response cache holds GATS's own list for its day: ``offset``
    answers the last rows, the newer code among them, without a request (sdk-core ADR-0061,
    decision 9; ADR-0074)."""
    tool = "usda_gats_list_hs6_commodities"
    first = await mcp_call(server, tool, {"origin": "upstream"})
    assert f" of 2910 rows (cap: 200 rows or 65536 bytes); {HS6_NOTE}; " in first["note"]
    last = await mcp_call(server, tool, {"origin": "upstream", "offset": 2900})
    assert [row["hs6_code"] for row in last["data"]][-1] == "020140"
    assert len(last["data"]) == 10
    assert sent_urls(newer_lists) == [OWN["list_hs6_commodities"]]


def test_gats_s_own_list_over_http(newer_lists: respx.Route) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xippios.usda.gats.http import router

    app = FastAPI()
    app.include_router(router)
    http = TestClient(app)
    answer = http.get(
        "/usda-gats/list_countries", params={"region_code": NEWER_REGION, "origin": "upstream"}
    )
    assert answer.status_code == 200, answer.text
    assert [row["country_code"] for row in answer.json()["data"]] == [NEWER_COUNTRY]
    assert answer.json()["meta"]["request"] == {"region_code": NEWER_REGION, "origin": "upstream"}
    assert sent_urls(newer_lists) == [OWN["list_regions"], OWN["list_countries"]]


@pytest.mark.parametrize(
    ("task", "name", "endpoint"), [(task, name, end) for task, name, _, end, *_ in LISTS], ids=IDS
)
def test_each_list_tool_states_its_requests_and_its_times(
    task: str, name: str, endpoint: str
) -> None:
    """The description an agent reads says which list answers, what a call sends under each
    ``origin``, retries counted, how long GATS's list is kept and what ``meta.retrieved_at`` is
    then (conventions §4, §8). The tests above hold what it states. The family check holds each
    text under 1,000 characters."""
    from xippios.core.mcp.server import _description

    description = " ".join(_description(getattr(tasks, task)).split())
    attempts = client.config.retry.max_attempts
    most, unit, kept = (
        (2, "requests", "each list") if task == "list_countries" else (1, "request", "the list")
    )
    assert (
        f"Answered from ``{endpoint}`` as packaged with this version (``reference/{name}.json``), "
        'without an upstream call, or with ``origin="upstream"`` from GATS\'s own list: one '
        f"call then sends at most {most} {unit}, {most * attempts} attempts with retries, and "
        f"{kept} is kept a day."
    ) in description
    assert (
        "``meta.retrieved_at`` is when the package fetched its list, or when GATS's own was read;"
    ) in description
    assert len(description) < 1000


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("task", "kind"),
    list(zip(IDS, ["region", "country", "code", "unit", "district"], strict=True)),
    ids=IDS,
)
async def test_the_line_of_origin_states_its_two_values(task: str, kind: str) -> None:
    """The line under ``Args:`` says what each value asks and that another one is refused."""
    tools = {tool.name: tool for tool in await server.list_tools()}
    schema = tools[f"usda_gats_{task}"].input_schema["properties"]["origin"]
    assert " ".join(schema["description"].split()) == (
        'The list that answers: ``"packaged"``, the list shipped with this version, with no '
        'request and no key, or ``"upstream"``, GATS\'s own list, read with the key by one '
        f"request and kept a day, for a {kind} that GATS added since. Any other value is refused "
        "before any request."
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("argument", "states"),
    [
        (
            "region_code",
            "a code that the packaged regions list lacks is refused, naming the closest "
            '(``"r05"`` names ``"R05"``), before any request; with ``origin="upstream"`` it costs '
            "one request for GATS's own list of regions, kept a day, and is refused, naming the "
            "closest, where that list lacks it too, before the countries are requested.",
        ),
        (
            "country_parent_code",
            "a code that the packaged countries list lacks is refused, naming the closest "
            '(``"as"`` names ``"AS"``), before any request; with ``origin="upstream"`` it is '
            "looked up in GATS's own list of countries, the one that answers, and refused, naming "
            "the closest, where that list lacks it too.",
        ),
    ],
)
async def test_the_lines_of_region_and_parent_state_their_check_and_their_look_up(
    argument: str, states: str
) -> None:
    """Under ``packaged`` a code that the packaged list lacks is refused, and under ``upstream``
    it is looked up in GATS's own (sdk-core ADR-0074, decisions 3 and 5)."""
    tools = {tool.name: tool for tool in await server.list_tools()}
    schema = tools["usda_gats_list_countries"].input_schema["properties"][argument]
    assert states in " ".join(schema["description"].split())
