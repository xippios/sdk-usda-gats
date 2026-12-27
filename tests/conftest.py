"""The built answer that several test modules serve, beside core's plugin."""

import httpx
import pytest

# Core's plugin keeps the default run offline and free of real keys (sdk-core ADR-0035),
# runs anyio tests on asyncio and serves the family check in tests/test_family.py; it sets
# each secret variable of ENV_VARS in _client.py to its placeholder, so none is named here.
pytest_plugins = ["xippios.core.testing.plugin"]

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
