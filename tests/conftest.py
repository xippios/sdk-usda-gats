"""The answers that several tests serve, one of them built, beside core's plugin."""

import json
from pathlib import Path

import httpx
import pytest
import respx
from xippios.core.testing import fixture_path, load_fixture

# Core's plugin keeps the default run offline and free of real keys (sdk-core ADR-0035),
# runs anyio tests on asyncio and serves the family check in tests/test_family.py; it sets
# each secret variable of ENV_VARS in _client.py to its placeholder, so none is named here.
pytest_plugins = ["xippios.core.testing.plugin"]

FIXTURES = Path(__file__).parent / "fixtures"

OVER_RATE_LIMIT = {
    "error": {
        "code": "OVER_RATE_LIMIT",
        "message": (
            "You have exceeded your rate limit. Try again later or contact us for "
            "assistance: https://api.fas.usda.gov:443"
        ),
    }
}
"""NOT RECORDED here: the body of the 429 that sdk-usda-psd recorded behind the same gateway
(its ``tests/fixtures/get_commodities/over_rate_limit.json``, 2026-10-23), served in memory
at a GATS path, since the gateway answers a spent quota alike on every path behind it
(conventions §10, kind 3)."""
SPENT = {"Retry-After": "3151", "x-ratelimit-limit": "1000", "x-ratelimit-remaining": "0"}
"""NOT RECORDED here: three quota headers of sdk-usda-psd's recorded 429, ``retry-after``,
``x-ratelimit-limit`` and ``x-ratelimit-remaining``, served with its body at a GATS path
(conventions §10, kind 3)."""


@pytest.fixture
def over_rate_limit() -> httpx.Response:
    """The gateway's answer once the key's quota is spent, for a test to serve at a GATS path.

    NOT RECORDED here: sdk-usda-psd's recorded 429, its body ``OVER_RATE_LIMIT`` and its three
    quota headers ``SPENT``, which the gateway answers alike on every path behind it
    (conventions §10, kind 3).
    """
    return httpx.Response(429, json=OVER_RATE_LIMIT, headers=SPENT)


@pytest.fixture
def newer_lists(respx_mock: respx.MockRouter) -> respx.Route:
    """GATS's five lists that the package ships, each with a code that GATS added since, one
    route for the five, whose ``sent_urls`` names the lists that a test's calls read.

    NOT RECORDED: the recorded answer ``all`` of each list's wrapper with one record added in
    memory, region ``R77``, country ``Q9`` of that region, HS6 code ``020140``, unit 108 and
    customs district 62, which neither GATS's list nor the packaged one holds (conventions §10,
    kind 4). ``test_tasks.py`` looks the country, the district and the HS6 code up, and
    ``test_lists.py`` lists all five.
    """
    added: dict[str, tuple[str, dict[str, object]]] = {
        "/api/gats/regions": (
            "get_regions",
            {"regionCode": "R77", "regionName": "Region Added Since"},
        ),
        "/api/gats/countries": (
            "get_countries",
            {
                "countryCode": "Q9",
                "regionCode": "R77",
                "countryParentCode": "Q9",
                "countryName": "Country Added Since",
                "description": None,
                "isO3Code": "X99",
                "discontinuedOn": None,
                "gencCode": None,
            },
        ),
        "/api/gats/unitsOfMeasure": (
            "get_units_of_measure",
            {
                "unitOfMeasureId": 108,
                "unitOfMeasureCode": "UAS",
                "unitOfMeasureName": "Unit Added Since",
                "unitOfMeasureDescription": "Unit Added Since",
            },
        ),
        "/api/gats/customsDistricts": (
            "get_customs_districts",
            {
                "customsDistrictId": 62,
                "customsDistrictName": "DISTRICT ADDED SINCE",
                "customsDistrictRegionCode": "EC",
                "customsDistrictRegionName": "EAST COAST DISTRICTS",
            },
        ),
        "/api/gats/HS6Commodities": (
            "get_hs6_commodities",
            {
                "hS6Code": "020140",
                "commodityName": "Code Added Since",
                "commodityDescription": "Code Added Since",
                "censusUOMId1": 47,
                "censusUOMId2": 0,
                "fasConvertedUOMId": 47,
                "fasNonConvertedUOMId": 47,
            },
        ),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        wrapper, record = added[request.url.path]
        recorded = json.loads(load_fixture(fixture_path(FIXTURES, wrapper, "all")).response.body)
        return httpx.Response(200, json=[*recorded, record])

    return respx_mock.get(path__in=tuple(added)).mock(side_effect=answer)
