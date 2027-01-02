"""``scripts/record_partner_codes.py`` offline: its recordings, its limit, its stops, its files.

The script records what a parent, two children of Australia and three region codes answer in
August 2026 (https://github.com/xippios/sdk-usda-gats/issues/25). These tests send nothing
upstream: each request is answered by a recording of GATS served at the path of the code the
test asks for, and the fixtures are written to a folder of the test's own.
"""

import importlib.util
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
import respx
from xippios.core.testing import FixtureResponse, fixture_path, load_fixture
from xippios.core.testing.plugin import PLACEHOLDER_KEY

from xippios.usda.gats import api
from xippios.usda.gats._client import BASE_URL
from xippios.usda.gats._version import __version__
from xippios.usda.gats.params import COUNTRIES

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "record_partner_codes.py"
FIXTURES = ROOT / "tests" / "fixtures"
GATS_CLIENT = f"xippios-usda-gats/{__version__} (+https://github.com/xippios)"
"""The User-Agent of this package's client, in core's one format (conventions §6)."""
URLS = [
    f"{BASE_URL}/api/gats/censusImports/partnerCode/Y1/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusReExports/partnerCode/Y1/year/2026/month/8",
    f"{BASE_URL}/api/gats/customsDistrictImports/partnerCode/Y1/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusExports/partnerCode/CK/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusExports/partnerCode/KT/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusExports/partnerCode/05/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusExports/partnerCode/13/year/2026/month/8",
    f"{BASE_URL}/api/gats/censusExports/partnerCode/16/year/2026/month/8",
]
"""The eight requests of a run, in order."""
FILES = [
    "get_census_import/Y1_2026_8.json",
    "get_census_re_exports/Y1_2026_8.json",
    "get_customs_districts_imports/Y1_2026_8.json",
    "get_census_exports/CK_2026_8.json",
    "get_census_exports/KT_2026_8.json",
    "get_census_exports/05_2026_8.json",
    "get_census_exports/13_2026_8.json",
    "get_census_exports/16_2026_8.json",
]
"""The fixture each request is written to, in order, under ``tests/fixtures/``."""


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("record_partner_codes", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["record_partner_codes"] = module
    spec.loader.exec_module(module)
    return module


recorder = load_script()


def recorded(wrapper: str, case: str) -> FixtureResponse:
    return load_fixture(fixture_path(FIXTURES, wrapper, case)).response


def test_a_run_records_eight_exchanges_each_of_one_wrapper_once() -> None:
    """``Y1`` through the imports, the re-exports and the district imports, ``CK`` and
    ``KT`` and the region codes ``05``, ``13`` and ``16`` through the exports: 8 requests
    with the key, each sent once by core's ``record``, so 8 attempts, and the limit is the
    count."""
    assert [f"{BASE_URL}{recording.request_path}" for recording in recorder.RECORDINGS] == URLS
    assert [f"{r.wrapper}/{r.case}.json" for r in recorder.RECORDINGS] == FILES
    assert recorder.LIMIT == len(recorder.RECORDINGS) == 8
    assert (recorder.YEAR, recorder.MONTH) == (2026, 8)
    assert recorder.FIXTURES == FIXTURES, "the repository's fixtures by default"


def test_every_code_is_one_the_task_layer_admits_for_the_month() -> None:
    """Each code is listed; ``Y1`` is the parent of nine islands, ``CK`` and ``KT`` children
    of ``AS``, and ``05``, ``13`` and ``16`` codes of region ``R99`` that are nobody's
    parent."""
    for recording in recorder.RECORDINGS:
        recorder.validate_country_code(recording.code, "partner_code")
    assert COUNTRIES.name_of("Y1") == "Leeward-Windward Islands"
    assert [COUNTRIES.name_of(code) for code in ("CK", "KT")] == [
        "Cocos (Keeling) Islands",
        "Christmas Island",
    ]
    assert [COUNTRIES.name_of(code) for code in ("05", "13", "16")] == [
        "Latin American Integration Association",
        "US Miscellaneous Pacific Islands",
        "Southern African Customs Union",
    ]


EMPTY = recorded("get_census_exports", "NF_2026_8")
"""Norfolk Island's exports of August 2026: HTTP 200 with ``[]``."""

WRAPPERS: list[Callable[[str, int, int], Awaitable[Any]]] = [
    api.get_census_import,
    api.get_census_re_exports,
    api.get_customs_districts_imports,
    api.get_census_exports,
    api.get_census_exports,
    api.get_census_exports,
    api.get_census_exports,
    api.get_census_exports,
]


@pytest.mark.anyio
async def test_each_path_is_the_one_its_wrapper_sends(respx_mock: respx.MockRouter) -> None:
    """The recording's request is the request its wrapper sends for the same code and month.

    NOT RECORDED at these paths: Norfolk Island's recorded empty exports answer every
    wrapper's request, since the test asserts only what was sent (conventions §10, kind 3).
    """
    route = respx_mock.get(url__startswith=f"{BASE_URL}/api/gats/").mock(
        return_value=httpx.Response(EMPTY.status, headers=EMPTY.headers, content=EMPTY.content)
    )
    for wrapper, recording in zip(WRAPPERS, recorder.RECORDINGS, strict=True):
        assert wrapper.__name__ == recording.wrapper
        await wrapper(recording.code, 2026, 8)
    assert [str(call.request.url) for call in route.calls] == URLS


class Gats:
    """GATS answered from memory, every URL requested in order.

    NOT RECORDED at these paths: each request is answered with a recording of the same
    operation for another partner, the empty answers with Norfolk Island's empty exports and
    ``05`` with China's 777 exports, longer than a fixture keeps, since each test asserts what
    was sent and what the script writes of what came (conventions §10, kind 3).
    """

    def __init__(self, router: respx.MockRouter) -> None:
        self.sent: list[str] = []
        self.answers: dict[str, FixtureResponse | Exception] = dict(
            zip(
                URLS,
                [
                    recorded("get_census_import", "IC_2026_8"),
                    recorded("get_census_re_exports", "IC_2026_8"),
                    recorded("get_customs_districts_imports", "IC_2026_8"),
                    EMPTY,
                    recorded("get_census_exports", "AC_2026_8"),
                    recorded("get_census_exports", "CH_2026_8"),
                    EMPTY,
                    recorded("get_census_exports", "IC_2026_8"),
                ],
                strict=True,
            )
        )
        router.get(url__startswith=f"{BASE_URL}/api/gats/").mock(side_effect=self.answer)

    def answer(self, request: httpx.Request) -> httpx.Response:
        """The answer to ``request`` (conventions §10, kind 3)."""
        url = str(request.url)
        self.sent.append(url)
        assert request.headers["x-api-key"] == PLACEHOLDER_KEY, "the client's key is sent"
        assert request.headers["user-agent"] == GATS_CLIENT
        chosen = self.answers[url]
        if isinstance(chosen, Exception):
            raise chosen
        return httpx.Response(chosen.status, headers=chosen.headers, content=chosen.content)


@pytest.fixture
def gats(respx_mock: respx.MockRouter) -> Gats:
    """GATS answered from memory by recordings of other partners (conventions §10, kind 3)."""
    return Gats(respx_mock)


def written(directory: Path) -> list[str]:
    return sorted(str(path.relative_to(directory)) for path in directory.rglob("*.json"))


def test_a_run_writes_each_answer_as_it_came_and_states_it(
    gats: Gats, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Eight requests in order, each written once at its wrapper's directory with the
    request's URL and without the key; an empty answer is written and said empty, and a body
    longer than ``MAX_BYTES`` is cut to whole records and marked with the whole count."""
    assert recorder.main(["--fixtures", str(tmp_path)]) == 0
    assert gats.sent == URLS
    assert written(tmp_path) == sorted(FILES)
    for url, name in zip(URLS, FILES, strict=True):
        text = (tmp_path / name).read_text(encoding="utf-8")
        assert PLACEHOLDER_KEY not in text, f"{name} holds the key"
        fixture = load_fixture(tmp_path / name)
        assert fixture.request.url == url
        assert fixture.response.status == 200
    cut = load_fixture(tmp_path / "get_census_exports/05_2026_8.json").response
    assert cut.truncated
    assert cut.original_count == 777
    assert len(cut.body.encode()) <= recorder.MAX_BYTES
    kept = len(json.loads(cut.body))
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (
        "sending at most 8 requests with the key to https://api.fas.usda.gov through "
        "xippios-usda-gats's client, each once: 8 attempts at most"
    )
    assert lines[1:] == [
        "Y1 (Leeward-Windward Islands): a parent's imports",
        "Y1 get_census_import: HTTP 200 with 74 records, written to "
        "get_census_import/Y1_2026_8.json",
        "Y1 (Leeward-Windward Islands): a parent's re-exports",
        "Y1 get_census_re_exports: HTTP 200 with 12 records, written to "
        "get_census_re_exports/Y1_2026_8.json",
        "Y1 (Leeward-Windward Islands): a parent's imports by district",
        "Y1 get_customs_districts_imports: HTTP 200 with 123 records, written to "
        "get_customs_districts_imports/Y1_2026_8.json",
        "CK (Cocos (Keeling) Islands): a child of AS beside A2",
        "CK get_census_exports: HTTP 200 with [], empty, written to "
        "get_census_exports/CK_2026_8.json",
        "KT (Christmas Island): a child of AS beside A2",
        "KT get_census_exports: HTTP 200 with 253 records, written to "
        "get_census_exports/KT_2026_8.json",
        "05 (Latin American Integration Association): a region code's exports",
        f"05 get_census_exports: HTTP 200 with 777 records, cut to the first {kept}, "
        f"{cut.original_bytes} bytes whole, written to get_census_exports/05_2026_8.json",
        "13 (US Miscellaneous Pacific Islands): a region code's exports",
        "13 get_census_exports: HTTP 200 with [], empty, written to "
        "get_census_exports/13_2026_8.json",
        "16 (Southern African Customs Union): a region code's exports",
        "16 get_census_exports: HTTP 200 with 92 records, written to "
        "get_census_exports/16_2026_8.json",
        "sent 8 requests",
    ]


def test_a_refusal_is_written_as_it_came_and_stops_the_run(
    gats: Gats, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A status other than 200 is recorded and stated, and nothing is sent after it.

    NOT RECORDED at this path: the gateway's recorded refusal of an invalid key answers the
    third request, as api.data.gov answers it on every path behind it (conventions §10, kind
    3).
    """
    refusal = recorded("get_regions", "invalid_key")
    gats.answers[URLS[2]] = refusal
    assert recorder.main(["--fixtures", str(tmp_path)]) == 1
    assert gats.sent == URLS[:3]
    assert written(tmp_path) == sorted(FILES[:3])
    assert load_fixture(tmp_path / FILES[2]).response.status == 403
    lines = capsys.readouterr().out.splitlines()
    assert lines[-2] == (
        f"Y1 get_customs_districts_imports: HTTP 403, {len(refusal.content)} bytes, written to "
        "get_customs_districts_imports/Y1_2026_8.json"
    )
    assert lines[-1] == (
        "stopped with 3 of 8 requests sent: Y1 get_customs_districts_imports was refused with "
        "HTTP 403, recorded"
    )


def test_a_redirect_writes_nothing_and_stops_the_run(
    gats: Gats, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Core's ``record`` refuses a 3xx after its one request and writes nothing; the run
    names it and stops.

    NOT RECORDED: Norfolk Island's recorded empty exports served at 301 with a
    ``Location``, a form GATS was not seen to send (conventions §10, kind 4).
    """
    moved = EMPTY.model_copy(
        update={"status": 301, "headers": [*EMPTY.headers, ("location", f"{URLS[3]}/moved")]}
    )
    gats.answers[URLS[3]] = moved
    assert recorder.main(["--fixtures", str(tmp_path)]) == 1
    assert gats.sent == URLS[:4], "not followed"
    assert written(tmp_path) == sorted(FILES[:3])
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("stopped with 4 of 8 requests sent: ")
    assert "301" in last


def test_a_request_that_fails_in_transit_stops_the_run(
    gats: Gats, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing is written for it, and nothing is sent after it."""
    gats.answers[URLS[1]] = httpx.ConnectError("connection refused")
    assert recorder.main(["--fixtures", str(tmp_path)]) == 1
    assert gats.sent == URLS[:2]
    assert written(tmp_path) == FILES[:1]
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("stopped with 2 of 8 requests sent: ")


def test_a_run_never_passes_its_limit(
    gats: Gats,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The limit is checked before each request."""
    monkeypatch.setattr(recorder, "LIMIT", 2)
    assert recorder.main(["--fixtures", str(tmp_path)]) == 1
    assert gats.sent == URLS[:2]
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == "stopped with 2 of 2 requests sent: the limit of 2 requests, 2 sent"


def test_a_run_is_not_sent_again_where_one_of_its_files_stands(gats: Gats, tmp_path: Path) -> None:
    """One file of the eight on disk refuses the run before any request."""
    standing = tmp_path / FILES[4]
    standing.parent.mkdir(parents=True)
    standing.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"recorded already: get_census_exports/KT_2026_8\.json"):
        recorder.main(["--fixtures", str(tmp_path)])
    assert gats.sent == []
