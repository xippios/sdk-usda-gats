"""``scripts/probe_census_figures.py`` offline: its requests, its limit, its stops and its reading.

The script sets the Census Bureau's figures of August 2026 beside the Census records GATS
answered (https://github.com/xippios/sdk-usda-gats/issues/26). These tests send nothing: a run
is handed invented answers by a replaced sender, or answered by recordings of GATS served at
the Census URLs where a test asserts what was sent.
"""

import hashlib
import importlib.util
import json
import sys
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
import respx
from xippios.core import TransportError
from xippios.core.testing import FixtureResponse, fixture_path, load_fixture

from xippios.usda.gats._version import __version__

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "probe_census_figures.py"
FIXTURES = ROOT / "tests" / "fixtures"
GATS_CLIENT = f"xippios-usda-gats/{__version__} (+https://github.com/xippios)"
"""The User-Agent of this package's client, in core's one format (conventions §6)."""
EXPORTS = "https://api.census.gov/data/timeseries/intltrade/exports/hs"
IMPORTS = "https://api.census.gov/data/timeseries/intltrade/imports/hs"
EXPORT_GET = "E_COMMODITY%2CCTY_NAME%2CDF%2CALL_VAL_MO%2CQTY_1_MO%2CQTY_2_MO%2CUNIT_QY1%2CUNIT_QY2"
IMPORT_GET = (
    "I_COMMODITY%2CCTY_NAME%2CGEN_VAL_MO%2CGEN_CIF_MO%2CGEN_CHA_MO%2CGEN_QY1_MO%2CGEN_QY2_MO"
    "%2CCON_VAL_MO%2CCON_CIF_MO%2CCON_CHA_MO%2CCON_QY1_MO%2CCON_QY2_MO%2CUNIT_QY1%2CUNIT_QY2"
)
URLS = [
    f"{EXPORTS}/variables.json",
    f"{IMPORTS}/variables.json",
    f"{EXPORTS}?get={EXPORT_GET}&CTY_CODE=5700&COMM_LVL=HS10&time=2026-08",
    f"{EXPORTS}?get={EXPORT_GET}&CTY_CODE=4000&COMM_LVL=HS10&time=2026-08",
    f"{IMPORTS}?get={IMPORT_GET}&CTY_CODE=5700&COMM_LVL=HS10&time=2026-08",
]
"""The five requests of a run, in order, as the client sends them."""
NAMES = [
    "exports-variables.json",
    "imports-variables.json",
    "exports-CH.json",
    "exports-IC.json",
    "imports-CH.json",
]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("probe_census_figures", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["probe_census_figures"] = module
    spec.loader.exec_module(module)
    return module


probe = load_script()


def gats(wrapper: str, case: str) -> list[dict[str, Any]]:
    """The records of a recording of GATS, every figure a ``Decimal`` as written."""
    body = load_fixture(fixture_path(FIXTURES, wrapper, case)).response.body
    records: list[dict[str, Any]] = json.loads(body, parse_float=Decimal)
    return records


UNIT_CODES = probe.unit_codes()


def unit(record: Mapping[str, Any], field: str) -> str:
    return str(UNIT_CODES[int(record[field])])


def figure(value: Decimal) -> str:
    """A figure as the invented tables write it: an integer's digits, as text."""
    return str(int(value))


# The requests and the limit.


def test_a_run_sends_five_requests_without_a_key_each_once() -> None:
    """The two variable lists first, then the exports to China and to Iceland and the imports
    from China of August 2026: 5 requests, each sent once by core's ``send_once``, so 5
    attempts, and the limit is the count."""
    assert [request.url for request in probe.REQUESTS] == URLS
    assert [request.name for request in probe.REQUESTS] == NAMES
    assert probe.LIMIT == len(probe.REQUESTS) == 5
    assert probe.REQUESTS == probe.VARIABLES + probe.DATA


def test_a_data_request_names_variables_of_its_own_dataset() -> None:
    """Every variable a data request names but ``time`` is checked against its dataset's list,
    the predicates ``CTY_CODE`` and ``COMM_LVL`` among them."""
    exports, iceland, imports = probe.DATA
    assert exports.names == iceland.names
    assert exports.names == (*probe.EXPORT_FIELDS, "CTY_CODE", "COMM_LVL")
    assert imports.names == (*probe.IMPORT_FIELDS, "CTY_CODE", "COMM_LVL")
    assert [request.dataset for request in probe.DATA] == ["exports", "exports", "imports"]


def test_each_recording_compared_holds_the_fields_compared() -> None:
    """The four recordings of GATS for August 2026 carry every field the comparison reads."""
    assert [beside.fixture for beside in probe.BESIDE] == [
        "get_census_exports/CH_2026_8.json",
        "get_census_exports/IC_2026_8.json",
        "get_census_re_exports/IC_2026_8.json",
        "get_census_import/CH_2026_8.json",
    ]
    for beside in probe.BESIDE:
        records = gats(beside.wrapper, beside.case)
        assert records, beside.fixture
        fields = {"hS10Code", "censusUOMId1", "censusUOMId2", *beside.values, *beside.quantities}
        assert all(fields <= set(record) for record in records), beside.fixture
        request = next(request for request in probe.DATA if request.name == beside.answer)
        census = {beside.key, *beside.census_values, *beside.census_quantities}
        assert census <= set(request.names), beside.answer
        if beside.split is not None:
            assert beside.split in request.names


# The reading of an answer.


def test_a_variable_list_reads_each_name_and_its_label() -> None:
    """The list below is an input of the test, not an answer from the Census Bureau."""
    content = json.dumps(
        {"variables": {"ALL_VAL_MO": {"label": "Value"}, "time": {"label": "Month"}}}
    ).encode()
    assert probe.listed(content) == {"ALL_VAL_MO": "Value", "time": "Month"}
    for unreadable in (b"[]", b'{"variables": []}', b"<html></html>", b""):
        with pytest.raises(probe.Unreadable, match="no variable list"):
            probe.listed(unreadable)


def test_a_table_reads_its_rows_by_the_first_rows_names() -> None:
    """The tables below are inputs of the test, not answers from the Census Bureau."""
    content = b'[["E_COMMODITY","ALL_VAL_MO"],["0101210010","12"],["0101210020",null]]'
    assert probe.table_of(content) == [
        {"E_COMMODITY": "0101210010", "ALL_VAL_MO": "12"},
        {"E_COMMODITY": "0101210020", "ALL_VAL_MO": None},
    ]
    assert probe.table_of(b"") == [], "no content is no row"
    assert probe.table_of(b'[["E_COMMODITY"]]') == [], "a header alone is no row"
    for unreadable in (b"{}", b"[]", b'[["A","B"],["1"]]', b"error: unknown variable"):
        with pytest.raises(probe.Unreadable, match="no table"):
            probe.table_of(unreadable)


# A run handed invented answers.


def exports_rows(records: Iterable[Mapping[str, Any]], df: str, name: str) -> list[list[Any]]:
    """Rows in the shape the exports request asks for, from records of GATS.

    The rows are an input of the test, not an answer from the Census Bureau.
    """
    return [
        [
            record["hS10Code"],
            name,
            df,
            figure(record["value"]),
            figure(record["quantity1"]),
            figure(record["quantity2"]),
            unit(record, "censusUOMId1"),
            unit(record, "censusUOMId2"),
            "5700" if name == "CHINA" else "4000",
            "HS10",
            "2026-08",
        ]
        for record in records
    ]


def imports_rows(records: Iterable[Mapping[str, Any]]) -> list[list[Any]]:
    """Rows in the shape the imports request asks for, from records of GATS, each import
    field under the Census field the test pairs it with.

    The rows are an input of the test, not an answer from the Census Bureau.
    """
    return [
        [
            record["hS10Code"],
            "CHINA",
            figure(record["value"]),
            figure(record["value"] + record["cifValue"]),
            figure(record["cifValue"]),
            figure(record["quantity1"]),
            figure(record["quantity2"]),
            figure(record["consumptionValue"]),
            figure(record["consumptionCIFValue"]),
            figure(record["consumptionCIFValue"] - record["consumptionValue"]),
            figure(record["consumptionQuantity1"]),
            figure(record["consumptionQuantity2"]),
            unit(record, "censusUOMId1"),
            unit(record, "censusUOMId2"),
            "5700",
            "HS10",
            "2026-08",
        ]
        for record in records
    ]


def answers() -> dict[str, tuple[int, bytes]]:
    """The five answers of a run, by the request's name, built from the recordings of GATS.

    Each answer is an input of the test, not an answer from the Census Bureau.
    """
    names: dict[str, dict[str, dict[str, str]]] = {"exports": {}, "imports": {}}
    for request in probe.DATA:
        for name in request.names:
            names[request.dataset][name] = {"label": f"{name}, Monthly"}
    names["exports"]["ALL_VAL_MO"] = {"label": "Total Value, in dollars"}
    header = [*probe.EXPORT_FIELDS, "CTY_CODE", "COMM_LVL", "time"]
    china = exports_rows(gats("get_census_exports", "CH_2026_8"), "1", "CHINA")
    iceland = exports_rows(gats("get_census_exports", "IC_2026_8"), "1", "ICELAND")
    iceland += exports_rows(gats("get_census_re_exports", "IC_2026_8"), "2", "ICELAND")
    imports = imports_rows(gats("get_census_import", "CH_2026_8"))
    import_header = [*probe.IMPORT_FIELDS, "CTY_CODE", "COMM_LVL", "time"]
    return {
        "exports-variables.json": (200, json.dumps({"variables": names["exports"]}).encode()),
        "imports-variables.json": (200, json.dumps({"variables": names["imports"]}).encode()),
        "exports-CH.json": (200, json.dumps([header, *china]).encode()),
        "exports-IC.json": (200, json.dumps([header, *iceland]).encode()),
        "imports-CH.json": (200, json.dumps([import_header, *imports]).encode()),
    }


class Census:
    """A replaced sender: each request's URL kept, each answered from ``answers``.

    Every answer it hands over is an input of the test, not an answer from the Census Bureau.
    """

    def __init__(self) -> None:
        self.answers: dict[str, tuple[int, bytes] | Exception] = dict(answers())
        self.sent: list[str] = []

    def __call__(self, request: Any) -> httpx.Response:
        self.sent.append(request.url)
        answer = self.answers[request.name]
        if isinstance(answer, Exception):
            raise answer
        status, content = answer
        media = "application/json;charset=utf-8" if content else "text/plain"
        return httpx.Response(
            status,
            headers={"content-type": media},
            content=content,
            request=httpx.Request("GET", request.url),
        )


@pytest.fixture
def census() -> Census:
    """A replaced sender handing over invented answers, each an input of the test, not an
    answer from the Census Bureau."""
    return Census()


Run = Callable[..., int]


def manifest(directory: Path) -> list[list[str]]:
    lines = (directory / "manifest.tsv").read_text(encoding="utf-8").splitlines()
    return [line.split("\t") for line in lines]


def test_a_run_keeps_every_answer_and_sets_it_beside_the_records(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Five requests in order, each answer kept with its manifest line, then the comparison,
    which finds each pairing the invented answers hold and names the label with a currency."""
    assert probe.main(["--keep", str(tmp_path)], send=census) == 0
    assert census.sent == URLS
    assert [line[:3] for line in manifest(tmp_path)] == [
        [name, url, "200"] for name, url in zip(NAMES, URLS, strict=True)
    ]
    for name, _url, _status, _media, size, digest, came in manifest(tmp_path):
        content = (tmp_path / name).read_bytes()
        assert (size, digest) == (str(len(content)), hashlib.sha256(content).hexdigest())
        assert came.endswith("Z")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (
        "sending at most 5 requests without a key to api.census.gov, each once: 5 attempts at most"
    )
    assert "exports ALL_VAL_MO: Total Value, in dollars (names a currency)" in lines
    assert "exports QTY_1_MO: QTY_1_MO, Monthly" in lines
    assert "sent 5 requests" in lines
    compared = lines[lines.index("sent 5 requests") + 1 :]
    assert (tmp_path / "comparison.txt").read_text(encoding="utf-8").splitlines() == compared
    assert compared[0] == (
        "exports to China: get_census_exports/CH_2026_8.json, 777 records, beside "
        "exports-CH.json (777 rows, CTY_NAME CHINA)"
    )
    assert "  in DF 1: 777 rows, 777 codes, 777 of the 777 records' codes" in compared
    assert "  value equals, of 777: ALL_VAL_MO in DF 1 777" in compared
    assert "  censusUOMId1 beside UNIT_QY1: 777 the same code" in compared
    assert "  censusUOMId2 beside UNIT_QY2: 777 the same code" in compared
    reexports = compared.index(
        "re-exports to Iceland: get_census_re_exports/IC_2026_8.json, 12 records, beside "
        "exports-IC.json (104 rows, CTY_NAME ICELAND)"
    )
    assert compared[reexports + 2] == "  in DF 2: 12 rows, 12 codes, 12 of the 12 records' codes"
    assert compared[reexports + 4].startswith("  value equals, of 12: ALL_VAL_MO in DF 2 12")
    imports = compared.index(
        "imports from China: get_census_import/CH_2026_8.json, 3294 records, beside "
        "imports-CH.json (3294 rows, CTY_NAME CHINA)"
    )
    assert compared[imports + 2].startswith("  value equals, of 3294: GEN_VAL_MO 3294")
    (cif,) = [line for line in compared[imports:] if line.startswith("  cifValue equals")]
    assert cif.startswith("  cifValue equals, of 3294: GEN_CHA_MO 3294")


def test_a_fraction_or_a_missing_figure_equals_nothing(tmp_path: Path) -> None:
    """A figure equals the record's only where both are numbers of the same value: ``394``
    equals ``394.0``, while ``394.5`` and ``null`` equal nothing.

    The table is an input of the test, not an answer from the Census Bureau.
    """
    beside = probe.BESIDE[0]
    records = gats(beside.wrapper, beside.case)
    header = [*probe.EXPORT_FIELDS, "CTY_CODE", "COMM_LVL", "time"]
    rows = exports_rows(records, "1", "CHINA")
    rows[0][3] = figure(records[0]["value"]) + ".5"
    rows[1][3] = None
    table = probe.table_of(json.dumps([header, *rows]).encode())
    lines = probe.compared(beside, table, FIXTURES)
    assert "  value equals, of 777: ALL_VAL_MO in DF 1 775" in lines


def test_domestic_and_foreign_rows_are_set_beside_apart_and_summed(tmp_path: Path) -> None:
    """Where a code has a row of each ``DF``, a record is compared with each and with their
    sum, so a record that holds both answers in the sum alone.

    The table is an input of the test, not an answer from the Census Bureau.
    """
    beside = probe.BESIDE[0]
    records = gats(beside.wrapper, beside.case)[:3]
    header = [*probe.EXPORT_FIELDS, "CTY_CODE", "COMM_LVL", "time"]
    domestic = [{**record, "value": record["value"] - 1} for record in records]
    foreign = [{**record, "value": Decimal(1)} for record in records]
    rows = exports_rows(domestic, "1", "CHINA") + exports_rows(foreign, "2", "CHINA")
    table = probe.table_of(json.dumps([header, *rows]).encode())
    lines = probe.compared(beside, table, FIXTURES)
    assert "  in DF 1: 3 rows, 3 codes, 3 of the 777 records' codes" in lines
    assert "  in DF 2: 3 rows, 3 codes, 3 of the 777 records' codes" in lines
    assert "  in DF 1+2: 6 rows, 3 codes, 3 of the 777 records' codes" in lines
    (value,) = [line for line in lines if line.startswith("  value equals")]
    assert value.startswith("  value equals, of 777: ALL_VAL_MO in DF 1+2 3"), value
    assert "ALL_VAL_MO in DF 1 " not in value


def test_an_empty_answer_is_kept_and_stated_and_the_run_goes_on(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Census's 204 without content is a result: it is kept, its line says empty, the last
    request is still sent, and the comparison says there is nothing to set beside."""
    census.answers["exports-IC.json"] = (204, b"")
    assert probe.main(["--keep", str(tmp_path)], send=census) == 0
    assert census.sent == URLS
    assert manifest(tmp_path)[3][:5] == ["exports-IC.json", URLS[3], "204", "text/plain", "0"]
    assert (tmp_path / "exports-IC.json").read_bytes() == b""
    lines = capsys.readouterr().out.splitlines()
    assert "exports-IC.json: empty" in lines
    assert (
        "exports to Iceland: get_census_exports/IC_2026_8.json, 92 records, beside "
        "exports-IC.json (0 rows, CTY_NAME none)"
    ) in lines
    assert lines.count("  the answer is empty: nothing to set beside") == 2


def test_a_refusal_is_kept_and_stated_and_stops_the_run(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An answer of another status than 200 or 204 is kept as it came, and nothing is sent
    after it: the run stops without a comparison."""
    census.answers["exports-CH.json"] = (400, b"error: unknown variable 'DF'")
    assert probe.main(["--keep", str(tmp_path)], send=census) == 1
    assert census.sent == URLS[:3]
    assert (tmp_path / "exports-CH.json").read_bytes() == b"error: unknown variable 'DF'"
    assert [line[2] for line in manifest(tmp_path)] == ["200", "200", "400"]
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == (
        "stopped with 3 of 5 requests sent: exports-CH.json was refused with HTTP 400, kept"
    )
    assert not (tmp_path / "comparison.txt").exists()


def test_a_variable_a_list_lacks_stops_the_run_before_any_data_request(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both lists are read, and a data request that names a variable its list lacks is not
    sent, nor is any other."""
    listed = json.loads(census.answers["exports-variables.json"][1])  # type: ignore[index]
    del listed["variables"]["DF"]
    census.answers["exports-variables.json"] = (200, json.dumps(listed).encode())
    assert probe.main(["--keep", str(tmp_path)], send=census) == 1
    assert census.sent == URLS[:2]
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == (
        "stopped with 2 of 5 requests sent: a variable list lacks what a data request names "
        "(exports-CH.json: DF; exports-IC.json: DF)"
    )


def test_an_answer_the_run_cannot_read_stops_it(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A 200 that is no variable list is kept, and the run stops at it."""
    census.answers["imports-variables.json"] = (200, b"<html>maintenance</html>")
    assert probe.main(["--keep", str(tmp_path)], send=census) == 1
    assert census.sent == URLS[:2]
    assert (tmp_path / "imports-variables.json").read_bytes() == b"<html>maintenance</html>"
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == (
        "stopped with 2 of 5 requests sent: the answer is no variable list: no object of variables"
    )


def test_a_run_stops_at_a_request_that_fails_in_transit_and_is_not_sent_again(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing is sent after it, what came before stays, and the folder is refused to a second
    run, which sends nothing."""
    census.answers["exports-IC.json"] = TransportError("connection refused")
    assert probe.main(["--keep", str(tmp_path)], send=census) == 1
    assert census.sent == URLS[:4]
    assert len(manifest(tmp_path)) == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == "stopped with 4 of 5 requests sent: connection refused"
    with pytest.raises(SystemExit, match="holds a run already; nothing was sent"):
        probe.main(["--keep", str(tmp_path)], send=census)
    assert census.sent == URLS[:4], "a run that stopped is not sent again"


def test_a_run_never_passes_its_limit(
    census: Census,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The limit is checked before each request."""
    monkeypatch.setattr(probe, "LIMIT", 2)
    assert probe.main(["--keep", str(tmp_path)], send=census) == 1
    assert census.sent == URLS[:2]
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == "stopped with 2 of 2 requests sent: the limit of 2 requests, 2 sent"


def test_a_kept_run_is_compared_again_without_a_request(
    census: Census, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--compare`` reads the folder alone, and refuses one that holds no run."""
    assert probe.main(["--keep", str(tmp_path)], send=census) == 0
    first = (tmp_path / "comparison.txt").read_text(encoding="utf-8")
    capsys.readouterr()
    assert probe.main(["--compare", str(tmp_path)], send=census) == 0
    assert census.sent == URLS, "nothing more was sent"
    assert capsys.readouterr().out == first
    with pytest.raises(SystemExit, match="holds no run; nothing was sent"):
        probe.main(["--compare", str(tmp_path / "none")])


# The one send, through core's send_once.


def recorded(wrapper: str, case: str) -> FixtureResponse:
    return load_fixture(fixture_path(FIXTURES, wrapper, case)).response


MONTH_13 = recorded("get_census_exports", "month_13")
"""GATS's month 13: HTTP 404 with an empty body."""


def test_each_request_goes_once_through_a_client_without_a_key(
    respx_mock: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default sender: core's ``send_once`` through a client of this package's name that
    holds no key, one request, no retry of a refusal.

    NOT RECORDED at this URL: GATS's recorded 404 of month 13 answers the first variable
    list, since the test asserts only what was sent and that the run stops at a refusal
    (conventions §10, kind 3).
    """
    route = respx_mock.get(url__startswith="https://api.census.gov/").mock(
        return_value=httpx.Response(
            MONTH_13.status, headers=MONTH_13.headers, content=MONTH_13.content
        )
    )
    assert probe.main(["--keep", str(tmp_path)]) == 1
    assert [str(call.request.url) for call in route.calls] == URLS[:1]
    (call,) = route.calls
    assert call.request.headers["user-agent"] == GATS_CLIENT
    assert "x-api-key" not in call.request.headers
    assert [line[:3] for line in manifest(tmp_path)] == [[NAMES[0], URLS[0], "404"]]
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == (
        "stopped with 1 of 5 requests sent: exports-variables.json was refused with HTTP 404, kept"
    )


@pytest.mark.parametrize(
    ("location", "named"),
    [
        (
            [("location", "/moved?to=there&from=here")],
            "its Location named https://api.census.gov/moved, a query of 2 parameters not shown",
        ),
        ([], "it named no Location"),
    ],
    ids=["relative-location-with-a-query", "no-location"],
)
def test_a_redirect_is_not_followed_nor_kept_and_stops_the_run_naming_where_it_pointed(
    respx_mock: respx.MockRouter,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    location: list[tuple[str, str]],
    named: str,
) -> None:
    """Core's ``send_once`` refuses a 3xx after its one request: the run names it and where
    it pointed, by the scheme, host and path of its ``Location``, keeps nothing of it and
    stops.

    NOT RECORDED: GATS's recorded 404 of month 13 served at 302 with or without a
    ``Location``; the Census API answered a data request with a 302 whose ``Location`` was
    not seen (conventions §10, kind 4).
    """
    headers = [*MONTH_13.headers, *location]
    route = respx_mock.get(url__startswith="https://api.census.gov/").mock(
        return_value=httpx.Response(302, headers=headers, content=MONTH_13.content)
    )
    assert probe.main(["--keep", str(tmp_path)]) == 1
    assert [str(call.request.url) for call in route.calls] == URLS[:1], "not followed"
    assert not (tmp_path / NAMES[0]).exists()
    assert manifest(tmp_path) == []
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith(
        f"stopped with 1 of 5 requests sent: {URLS[0]}: not followed and not kept, "
    )
    assert "HTTP 302 Found" in last
    assert last.endswith(f"; {named}")
