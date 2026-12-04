"""The list tasks: five answer from the packaged lists without a call, one fetches live.

The packaged files hold the records recorded in ``tests/fixtures/<wrapper>/all.json``,
which the refresh of 2026-10-28 fetched unchanged, so a task returning exactly what the
endpoint wrapper parses from that recording proves the package answers what upstream
answered.
Every test here runs with ``respx`` active: a request no route matches fails loudly, and
each packaged-list test checks that the tasks sent none. ``list_commodities`` replays the
HS10 recording through the client, whose cache keeps it for a day; core's plugin
empties every ``MemoryCache`` around each offline test (sdk-core ADR-0035).
"""

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from xippios.core import InvalidRequestError, PackagedList, UnknownCode
from xippios.core.client import cache_key
from xippios.core.testing import (
    ReplayFixture,
    assert_time_between,
    load_fixture,
    mcp_call,
    sent_urls,
)

from xippios.usda.gats import api, tasks
from xippios.usda.gats._client import BASE_URL, cache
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
WRAPPER = sys.modules["xippios.usda.gats.api.get_commodities"]
"""The wrapper's module: ``api.get_commodities`` is the function, which shadows it."""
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
    assert (
        "Every region of the packaged regions list holds a country of the packaged countries "
        "list, so a region it lacks would keep no country, and the package refuses it."
    ) in lower.value.message
    with pytest.raises(UnknownCode) as unknown:
        tasks.list_countries(region_code="Atlantis")
    assert unknown.value.closest == ()
    assert REGIONS_TASK in unknown.value.message, "no region is close: the list task"
    with pytest.raises(InvalidRequestError, match="region_code"):
        tasks.list_countries(region_code=5)  # type: ignore[arg-type]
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
    "every countryParentCode of the packaged countries list is a code of that list, so a code "
    "it lacks would keep no country, and the package refuses it."
)
"""Why ``list_countries`` refuses a ``country_parent_code`` the packaged list lacks."""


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
    close, the list task (https://github.com/xippios/sdk-usda-gats/issues/31)."""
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
    assert PARENT_REASON in lower.value.message
    with pytest.raises(UnknownCode) as unknown:
        tasks.list_countries(country_parent_code="ZZ")
    assert unknown.value.closest == ()
    assert COUNTRIES_TASK in unknown.value.message, "no code is close: the list task"
    assert PARENT_REASON in unknown.value.message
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


def test_list_commodities_fetches_live_once_and_answers_from_the_cache(
    replay_fixture: ReplayFixture,
) -> None:
    """One request for the HS10 list, which the client keeps for a day: the second call,
    with a filter, sends nothing, and its ``retrieved_at`` is when the list was stored."""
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
    assert route.call_count == 1, "the second call is answered from the cache"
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


@pytest.mark.parametrize("product_type", ["x", "R", "", "XM"])
def test_a_product_type_no_record_carries_is_refused_once_the_list_is_read(
    replay_fixture: ReplayFixture, product_type: str
) -> None:
    """The recorded HS10 list carries four product types, ``B``, ``X``, ``M`` and ``T``,
    which upstream documents nowhere, so the list itself says which a record carries: a
    product type none carries, compared as upstream writes it, is refused once the list was
    read, naming those it carries and saying what was sent, where it answered an empty list
    (https://github.com/xippios/sdk-usda-gats/issues/31; conventions §5)."""
    route = replay_fixture("get_commodities", "all")
    with pytest.raises(InvalidRequestError) as info:
        tasks.list_commodities(product_type=product_type)
    assert not isinstance(info.value, UnknownCode), "no packaged list holds the types"
    assert info.value.message == (
        f"product_type {product_type!r} is carried by no record of GATS's HS10 list, so it "
        "would keep none. The list (GATSData_GetCommodities) was read, and nothing else was "
        "sent. Its 24,936 records carry the product types 'B', 'X', 'M' and 'T', in the order "
        "the list first holds them, compared exactly as upstream writes them."
    )
    assert route.call_count == 1
    tasks.list_commodities(product_type="T")
    assert route.call_count == 1, "the next call from the cache"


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
    with pytest.raises(InvalidRequestError) as info:
        tasks._carried("x", commodities)
    assert info.value.message == (
        "product_type 'x' is carried by no record of GATS's HS10 list, so it would keep none. "
        "The list (GATSData_GetCommodities) was read, and nothing else was sent. "
        f"Its {count} records carry the product types {named}, in the order the list first "
        "holds them, compared exactly as upstream writes them."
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
        AssertionError, match="error: InvalidRequestError: product_type 'x' is carried by no"
    ):
        await mcp_call(server, "usda_gats_list_commodities", {"product_type": "x"})
    assert route.call_count == 1


def _count_parses(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the wrapper's calls of core's ``parse``, each record list it builds."""
    sizes: list[int] = []
    real = WRAPPER.parse

    def counted(*args: Any, **kwargs: Any) -> Any:
        records = real(*args, **kwargs)
        sizes.append(len(records))
        return records

    monkeypatch.setattr(WRAPPER, "parse", counted)
    return sizes


def _entry_time() -> datetime:
    entry = cache.get(cache_key("GET", httpx.URL(COMMODITIES_URL)))
    assert entry is not None
    return datetime.fromtimestamp(entry.stored_at, UTC)


def test_list_commodities_parses_the_list_once_per_cache_entry(
    replay_fixture: ReplayFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recorded HS10 list, one request: three searches within the day's entry parse
    it once and share the records it parsed, the same objects; ``meta.retrieved_at`` is
    still the entry's stored time on every hit. A new entry, here after the cache was
    cleared as an expired entry would be dropped, is fetched and parsed again: equal
    records, new objects, the new entry's time."""
    parses = _count_parses(monkeypatch)
    route = replay_fixture("get_commodities", "all")
    before = datetime.now(UTC)
    every = tasks.list_commodities()
    assert_time_between(every.meta.retrieved_at, before, datetime.now(UTC))
    wheat = tasks.list_commodities(search="wheat")
    fillets = tasks.list_commodities(hs10_code="0304")
    again = tasks.list_commodities()
    assert parses == [24936], "parsed once for the entry"
    assert route.call_count == 1
    stored = _entry_time()
    for result in (wheat, fillets, again):
        assert result.meta.retrieved_at == stored, "the entry's time on a hit"
    assert all(a is b for a, b in zip(again.data, every.data, strict=True)), "the same records"
    by_id = {id(c) for c in every.data}
    assert {id(c) for c in wheat.data} <= by_id
    assert (len(wheat.data), len(fillets.data)) == (168, 548)
    cache.clear()
    renewed = tasks.list_commodities()
    assert route.call_count == 2, "a new entry from the wire"
    assert parses == [24936, 24936], "and parsed again"
    assert renewed.data == every.data
    assert not any(a is b for a, b in zip(renewed.data, every.data, strict=True))
    assert renewed.meta.retrieved_at >= stored
    tasks.list_commodities(search="swine")
    assert parses == [24936, 24936], "the new entry's records serve the next search"
    assert sent_urls(route) == [COMMODITIES_URL, COMMODITIES_URL]


def test_a_slot_never_answers_for_another_answer(
    respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NOT RECORDED as such: the first answer is the recorded list served in memory, the
    second the recorded list's first record alone, changed in memory as a stand-in for a
    list upstream changed (conventions §10, kinds 3 and 4). Once the first answer's entry
    is gone, the slot it filled does not answer for the new one, which is parsed and returned."""
    parses = _count_parses(monkeypatch)
    body = load_fixture(COMMODITIES_FIXTURE).response.body
    assert isinstance(body, str)
    first_record = json.loads(body)[:1]
    route = respx_mock.get(COMMODITIES_URL).mock(
        side_effect=[
            httpx.Response(200, content=body.encode("utf-8")),
            httpx.Response(200, json=first_record),
        ]
    )
    assert len(tasks.list_commodities().data) == 24936
    assert len(tasks.list_commodities().data) == 24936, "from the entry and the slot"
    cache.clear()
    changed = tasks.list_commodities()
    assert [c.hs10_code for c in changed.data] == [first_record[0]["hS10Code"]]
    hit = tasks.list_commodities()
    assert hit.data == changed.data
    assert hit.meta.retrieved_at == _entry_time()
    assert parses == [24936, 1]
    assert route.call_count == 2


def test_an_answer_the_cache_does_not_keep_is_parsed_every_time(
    replay_fixture: ReplayFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An answer the cache does not store, one over the cache's bound say, has no entry
    to tie records to: each call fetches and parses it, and the slot stays empty, so it
    cannot answer for the entry a later answer gets."""
    parses = _count_parses(monkeypatch)
    route = replay_fixture("get_commodities", "all")
    monkeypatch.setattr(cache, "set", lambda key, value, *, path: None)
    tasks.list_commodities(search="wheat")
    tasks.list_commodities(search="swine")
    assert route.call_count == 2
    assert parses == [24936, 24936]
    assert WRAPPER._parsed is None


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
    paged cap, since the client's cache keeps the list for a day: ``offset`` answers the
    next rows from the cache, and a narrow query comes back whole, from the cache too
    (sdk-core ADR-0047, ADR-0061, decision 9)."""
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
