"""Set the Census Bureau's figures of August 2026 beside the Census records GATS answered.

A Census record of GATS carries ``quantity1``, ``quantity2`` and ``value`` beside four unit
ids, an import record five fields more, and neither the snapshot nor a record says which unit
goes with which quantity, what each value holds or in which currency
(https://github.com/xippios/sdk-usda-gats/issues/26). GATS serves these records "as reported
by US Census Bureau", and the Census Bureau publishes its figures in its international trade
API, whose variable lists answer without a key while every data query takes one: a data
request without a key is redirected to the API's page of a missing key, and the run stops
there (``docs/upstream/OBSERVED.md``, "No Census figure says which unit or currency a
record's figures carry"). One run reads, once each, the five requests of
``REQUESTS`` from api.census.gov: the variable lists of its two datasets by HS code, exports
and imports, then the HS10 exports to China (``CTY_CODE`` 5700) and to Iceland (4000) and the
HS10 imports from China, all of August 2026, the exports by ``DF``, domestic (1) and foreign
(2) exports apart. Then it sets the answers beside four recordings of GATS for the same
month, the exports to China and to Iceland, the re-exports to Iceland and the imports from
China (``BESIDE``): for each of GATS's fields, how many records equal each Census field of
their HS10 code, and whether each record's unit ids name the units that Census gives its two
quantities. Census applies its corrections once a year, as GATS's snapshot says, so the
recordings of 2026-10-25 and 2026-10-26 still stand for the month.

That is ``LIMIT``, 5 requests without a key to api.census.gov, each sent by core's
``send_once`` through a client of this package's name that holds no key, one request every
two seconds: once, never retried, never answered from a cache nor stored in one (sdk-core
ADR-0066, decision 3). So a run makes at most 5 attempts. The variable lists come first,
and no data request is sent that names a variable its dataset does not list, ``time`` apart,
the API's own predicate of a month.

The run records no fixture and writes nothing in the repository. ``--keep DIR`` runs it
once: each answer is written to DIR as it arrives, under the request's name, with its line in
``manifest.tsv``: the name, the URL, the status, the content type, the bytes, the sha256 and
the UTC time it came; the comparison is printed and written to ``comparison.txt``. An empty
answer, HTTP 204 or a table without rows, is a result: it is kept and stated, and the run goes
on. A refusal, any other status than 200 and 204, is kept and stated, and the run stops. A
redirect is not followed and not kept: ``send_once`` refuses it after its request, and the
run stops naming it and where it pointed, the scheme, host and path of its ``Location``, its
query counted and not shown. The run also stops at a variable a list lacks, at an answer it cannot
read, at a request that fails in transit and at the limit, and is not sent again: a folder
that holds a manifest is refused. ``--compare DIR`` sends nothing and sets the answers kept in
DIR beside the recordings again. Run from the repository root::

    uv run python scripts/probe_census_figures.py --keep .local/probe-census-figures
"""

import argparse
import dataclasses
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx
from xippios.core import AsyncClient, ClientConfig, PackagedList, RateLimit, XippiosError
from xippios.core.testing import fixture_path, load_fixture, send_once

from xippios.usda.gats._client import SOURCE
from xippios.usda.gats._version import __version__
from xippios.usda.gats.params import PACKAGE

CENSUS = "https://api.census.gov"
"""The Census Bureau's API, its host root."""

EXPORTS = "/data/timeseries/intltrade/exports/hs"
"""The dataset of US exports by HS code, by month."""

IMPORTS = "/data/timeseries/intltrade/imports/hs"
"""The dataset of US imports by HS code, by month."""

MONTH = "2026-08"
"""The month every data request asks for, as the API's ``time`` predicate writes it."""

CHINA = "5700"
"""China's ``CTY_CODE``, the Census Bureau's code of a country, which the answer names."""

ICELAND = "4000"
"""Iceland's ``CTY_CODE``."""

EXPORT_FIELDS = (
    "E_COMMODITY",
    "CTY_NAME",
    "DF",
    "ALL_VAL_MO",
    "QTY_1_MO",
    "QTY_2_MO",
    "UNIT_QY1",
    "UNIT_QY2",
)
"""What an exports request gets: the HS10 code, the country's name, domestic or foreign, the
month's value, its two quantities and their units."""

IMPORT_FIELDS = (
    "I_COMMODITY",
    "CTY_NAME",
    "GEN_VAL_MO",
    "GEN_CIF_MO",
    "GEN_CHA_MO",
    "GEN_QY1_MO",
    "GEN_QY2_MO",
    "CON_VAL_MO",
    "CON_CIF_MO",
    "CON_CHA_MO",
    "CON_QY1_MO",
    "CON_QY2_MO",
    "UNIT_QY1",
    "UNIT_QY2",
)
"""What the imports request gets: the HS10 code, the country's name, and for general imports
and imports for consumption apart the month's value, CIF value, charges and two quantities,
then the quantities' units."""

UNLISTED = frozenset({"time"})
"""The predicate that no variable list needs to name: the API's own month."""


@dataclasses.dataclass(frozen=True)
class Request:
    """One request a run sends.

    Attributes:
        name: The file its answer is kept in, e.g. ``"exports-CH.json"``.
        path: Its path on ``CENSUS``.
        params: Its query, in order, e.g. ``(("get", "E_COMMODITY,..."), ("time", MONTH))``.
        dataset: The dataset whose variables it names, ``"exports"`` or ``"imports"``.
        what: What it is read for.
    """

    name: str
    path: str
    params: tuple[tuple[str, str], ...]
    dataset: str
    what: str

    @property
    def url(self) -> str:
        """The URL as the client sends it, its query encoded."""
        return str(httpx.URL(CENSUS + self.path, params=self.params))

    @property
    def names(self) -> tuple[str, ...]:
        """The variables the request names, which its dataset's list must hold."""
        named: list[str] = []
        for key, value in self.params:
            for name in value.split(",") if key == "get" else [key]:
                if name not in UNLISTED and name not in named:
                    named.append(name)
        return tuple(named)


def _data(fields: Sequence[str], country: str) -> tuple[tuple[str, str], ...]:
    """The query of a data request: its fields, one country, HS10 codes, ``MONTH``."""
    return (("get", ",".join(fields)), ("CTY_CODE", country), ("COMM_LVL", "HS10"), ("time", MONTH))


VARIABLES = (
    Request(
        "exports-variables.json",
        f"{EXPORTS}/variables.json",
        (),
        "exports",
        "the variables of the exports by HS code, each with its label",
    ),
    Request(
        "imports-variables.json",
        f"{IMPORTS}/variables.json",
        (),
        "imports",
        "the variables of the imports by HS code, each with its label",
    ),
)
"""The two variable lists, read before any data request."""

DATA = (
    Request(
        "exports-CH.json",
        EXPORTS,
        _data(EXPORT_FIELDS, CHINA),
        "exports",
        "the HS10 exports to China of August 2026, domestic and foreign apart",
    ),
    Request(
        "exports-IC.json",
        EXPORTS,
        _data(EXPORT_FIELDS, ICELAND),
        "exports",
        "the HS10 exports to Iceland of August 2026, domestic and foreign apart",
    ),
    Request(
        "imports-CH.json",
        IMPORTS,
        _data(IMPORT_FIELDS, CHINA),
        "imports",
        "the HS10 imports from China of August 2026",
    ),
)
"""The three data requests, sent once both lists hold every variable they name."""

REQUESTS = VARIABLES + DATA
"""Every request a run sends, each once, in this order."""

LIMIT = 5
"""The most requests a run sends, one for each of ``REQUESTS``."""

PACE = RateLimit(per_minute=30, burst=1)
"""One request every two seconds."""

ANSWERED = frozenset({200, 204})
"""The statuses of an answer the run reads: a table, or no content."""

CURRENCY = re.compile(r"\$|dollar|\bUSD\b|currency", re.IGNORECASE)
"""What a variable's label says where it names a currency."""


@dataclasses.dataclass(frozen=True)
class Beside:
    """A recording of GATS and the Census answer it is set beside.

    Attributes:
        title: What is compared, e.g. ``"exports to China"``.
        wrapper: The recording's directory under ``tests/fixtures/``, its wrapper's name.
        case: The recording's case, e.g. ``"CH_2026_8"``.
        answer: The name of the Census answer, one of ``DATA``.
        key: The Census field of the HS10 code, ``"E_COMMODITY"`` or ``"I_COMMODITY"``.
        values: GATS's value fields compared.
        quantities: GATS's quantity fields compared.
        census_values: The Census value fields each of ``values`` is compared with.
        census_quantities: The Census quantity fields each of ``quantities`` is compared with.
        split: The Census field whose values are set beside the record apart, then summed,
            ``"DF"`` for the exports; ``None`` for none.
    """

    title: str
    wrapper: str
    case: str
    answer: str
    key: str
    values: tuple[str, ...]
    quantities: tuple[str, ...]
    census_values: tuple[str, ...]
    census_quantities: tuple[str, ...]
    split: str | None

    @property
    def fixture(self) -> str:
        """The recording's path under ``tests/fixtures/``."""
        return f"{self.wrapper}/{self.case}.json"


def _exports(title: str, wrapper: str, case: str, answer: str) -> Beside:
    """An exports or re-exports recording beside a Census exports answer, by ``DF``."""
    return Beside(
        title,
        wrapper,
        case,
        answer,
        key="E_COMMODITY",
        values=("value",),
        quantities=("quantity1", "quantity2"),
        census_values=("ALL_VAL_MO",),
        census_quantities=("QTY_1_MO", "QTY_2_MO"),
        split="DF",
    )


BESIDE = (
    _exports("exports to China", "get_census_exports", "CH_2026_8", "exports-CH.json"),
    _exports("exports to Iceland", "get_census_exports", "IC_2026_8", "exports-IC.json"),
    _exports("re-exports to Iceland", "get_census_re_exports", "IC_2026_8", "exports-IC.json"),
    Beside(
        "imports from China",
        "get_census_import",
        "CH_2026_8",
        "imports-CH.json",
        key="I_COMMODITY",
        values=("value", "consumptionValue", "consumptionCIFValue", "cifValue"),
        quantities=("quantity1", "quantity2", "consumptionQuantity1", "consumptionQuantity2"),
        census_values=(
            "GEN_VAL_MO",
            "GEN_CIF_MO",
            "GEN_CHA_MO",
            "CON_VAL_MO",
            "CON_CIF_MO",
            "CON_CHA_MO",
        ),
        census_quantities=("GEN_QY1_MO", "GEN_QY2_MO", "CON_QY1_MO", "CON_QY2_MO"),
        split=None,
    ),
)
"""Each recording of GATS for August 2026 and the Census answer it is set beside."""

UNIT_PAIRS = (("censusUOMId1", "UNIT_QY1"), ("censusUOMId2", "UNIT_QY2"))
"""GATS's unit ids and the Census units they are set beside."""

DIFFERING = 6
"""The most pairs of differing unit codes a line shows, the most frequent first."""

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
"""The recordings of GATS that the answers are set beside."""


class Stop(Exception):
    """The run ends here: its limit, a refusal, a redirect or a variable a list lacks."""


class Unreadable(Stop):
    """An answer the run cannot read: no variable list, or no table of rows."""


Send = Callable[[Request], httpx.Response]
"""How a run sends one request and gets its answer."""


def say(line: str) -> None:
    """Print the line at once, so that a run that stops leaves what it read."""
    print(line, flush=True)  # noqa: T201


class Seen:
    """The last answer a client observed, its ``ClientConfig.observe``.

    Core's ``send_once`` refuses a redirect by its status and names no header's value
    (sdk-core ADR-0066, decision 4), so the run reads its ``Location`` here.

    Attributes:
        last: The last answer observed, or ``None`` before the first.
    """

    def __init__(self) -> None:
        self.last: httpx.Response | None = None

    def __call__(self, response: httpx.Response) -> None:
        """Keep the answer as the last observed."""
        self.last = response

    def redirected(self) -> bool:
        """Whether the last answer observed is a redirect, a 3xx."""
        return self.last is not None and self.last.is_redirect

    def pointed(self) -> str:
        """Where the last answer pointed, in words.

        Its ``Location`` resolved against the request's URL, named by its scheme, host and
        path, the query counted and not shown.
        """
        answer = self.last
        location = None if answer is None else answer.headers.get("location")
        if answer is None or location is None:
            return "it named no Location"
        target = answer.request.url.join(location)
        named = f"its Location named {target.copy_with(query=None, fragment=None)}"
        count = len(target.params.multi_items())
        if count:
            named += f", a query of {count} parameter{'s' if count > 1 else ''} not shown"
        return named


def built(seen: Seen) -> AsyncClient:
    """A client named as this package's is, holding no key, at the pace of ``PACE``.

    Every answer it observes is kept in ``seen``.
    """
    config = ClientConfig(
        source=SOURCE, version=__version__, base_url=CENSUS, rate_limit=PACE, observe=seen
    )
    return AsyncClient(config)


def sender() -> Send:
    """Send a request once by core's ``send_once`` through a client of ``built``, without a key.

    A redirect's refusal names where it pointed.
    """
    seen = Seen()
    client = built(seen)

    def send(request: Request) -> httpx.Response:
        seen.last = None
        try:
            return send_once(client, request.path, params=dict(request.params), auth=None)
        except ValueError as refused:
            if not seen.redirected():
                raise
            raise ValueError(f"{refused}; {seen.pointed()}") from None

    return send


def listed(content: bytes) -> dict[str, str]:
    """A variable list: each variable's name and its label.

    Raises:
        Unreadable: The answer is no JSON object whose ``variables`` maps each name to an
            object.
    """
    try:
        answer = json.loads(content)
    except ValueError:
        answer = None
    variables = answer.get("variables") if isinstance(answer, dict) else None
    if not isinstance(variables, dict) or not all(isinstance(v, dict) for v in variables.values()):
        raise Unreadable("the answer is no variable list: no object of variables")
    return {name: str(variable.get("label", "")) for name, variable in variables.items()}


def table_of(content: bytes) -> list[dict[str, Any]]:
    """A data answer's rows, each by the names of the answer's first row; ``[]`` for none.

    The API answers a table, a JSON array of arrays whose first array names the columns, and
    a query without rows with no content at all.

    Raises:
        Unreadable: The content is neither empty nor such a table.
    """
    if not content.strip():
        return []
    try:
        table = json.loads(content)
    except ValueError:
        table = None
    if (
        not isinstance(table, list)
        or not table
        or not all(isinstance(row, list) and len(row) == len(table[0]) for row in table)
        or not all(isinstance(name, str) for name in table[0])
    ):
        raise Unreadable("the answer is no table: no array of rows under one row of names")
    names = table[0]
    return [dict(zip(names, row, strict=True)) for row in table[1:]]


def number(value: Any) -> Decimal | None:
    """A figure as a ``Decimal``; ``None`` for no figure."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation:
        return None


class Run:
    """One networked run: its folder, how it sends, and the requests it has sent.

    Attributes:
        directory: Where each answer is written as it arrives.
        send: How each request is sent.
        sent: The requests sent so far.
    """

    def __init__(self, directory: Path, send: Send) -> None:
        self.directory = directory
        self.send = send
        self.sent = 0

    def fetch(self, request: Request) -> bytes:
        """Send the request once, keep its answer, and return its content.

        The limit is checked before the request, and the answer is kept before its status is
        read, so that a refusal the run stops at stays on disk.

        Raises:
            Stop: The limit is reached, the answer is a redirect, which is not followed and
                not kept, or a refusal, which is kept.
        """
        if self.sent >= LIMIT:
            raise Stop(f"the limit of {LIMIT} requests, {self.sent} sent")
        self.sent += 1
        try:
            response = self.send(request)
        except ValueError as refused:
            raise Stop(f"{request.url}: not followed and not kept, {refused}") from None
        came = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        content = response.content
        media = response.headers.get("content-type", "") or "-"
        (self.directory / request.name).write_bytes(content)
        row = (
            request.name,
            str(response.request.url),
            response.status_code,
            media,
            len(content),
            hashlib.sha256(content).hexdigest(),
            came,
        )
        with (self.directory / "manifest.tsv").open("a", encoding="utf-8") as manifest:
            manifest.write("\t".join(str(value) for value in row) + "\n")
        say(f"{response.request.url}: HTTP {response.status_code}, {media}, {len(content)} bytes")
        if response.status_code not in ANSWERED:
            raise Stop(f"{request.name} was refused with HTTP {response.status_code}, kept")
        return content

    def whole(self) -> None:
        """Both variable lists, then the three data requests once every name is listed.

        Raises:
            Stop: As ``fetch`` does, at a list or a table it cannot read, and before any data
                request when a list lacks a variable that one names.
        """
        lists: dict[str, dict[str, str]] = {}
        for request in VARIABLES:
            lists[request.dataset] = listed(self.fetch(request))
        for line in labels(lists):
            say(line)
        missing = {
            request.name: [name for name in request.names if name not in lists[request.dataset]]
            for request in DATA
        }
        unlisted = {name: names for name, names in missing.items() if names}
        if unlisted:
            named = "; ".join(f"{name}: {', '.join(names)}" for name, names in unlisted.items())
            raise Stop(f"a variable list lacks what a data request names ({named})")
        for request in DATA:
            rows = table_of(self.fetch(request))
            say(f"{request.name}: {len(rows)} rows" if rows else f"{request.name}: empty")


def labels(lists: Mapping[str, Mapping[str, str]]) -> list[str]:
    """The label of each variable the data requests name, as its dataset's list gives it."""
    lines: list[str] = []
    for dataset in ("exports", "imports"):
        names = [name for request in DATA if request.dataset == dataset for name in request.names]
        for name in dict.fromkeys(names):
            label = lists.get(dataset, {}).get(name)
            if label is None:
                lines.append(f"{dataset} {name}: not listed")
                continue
            currency = " (names a currency)" if CURRENCY.search(label) else ""
            lines.append(f"{dataset} {name}: {label}{currency}")
    return lines


def recorded(beside: Beside, fixtures: Path) -> list[dict[str, Any]]:
    """The records of GATS's recording, every figure a ``Decimal`` as written."""
    response = load_fixture(fixture_path(fixtures, beside.wrapper, beside.case)).response
    records: list[dict[str, Any]] = json.loads(response.body, parse_float=Decimal)
    return records


def summed(
    rows: Iterable[Mapping[str, Any]], key: str, fields: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """Each code's row, its ``fields`` summed over the rows that share the code.

    Every other field keeps the first row's value; ``rows`` counts the rows of the code.
    """
    by_code: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = str(row.get(key, ""))
        kept = by_code.get(code)
        if kept is None:
            kept = {**row, "rows": 0, **{field: number(row.get(field)) for field in fields}}
            by_code[code] = kept
        else:
            for field in fields:
                added = number(row.get(field))
                kept[field] = None if kept[field] is None or added is None else kept[field] + added
        kept["rows"] += 1
    return by_code


def views(beside: Beside, rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The answer's rows by code: by each value of ``split`` apart, then all summed."""
    fields = beside.census_values + beside.census_quantities
    if beside.split is None:
        return {"": summed(rows, beside.key, fields)}
    groups = sorted({str(row.get(beside.split, "")) for row in rows})
    seen = {
        f" in {beside.split} {group}": summed(
            [row for row in rows if str(row.get(beside.split, "")) == group], beside.key, fields
        )
        for group in groups
    }
    if len(groups) > 1:
        seen[f" in {beside.split} {'+'.join(groups)}"] = summed(rows, beside.key, fields)
    return seen


def unit_codes() -> dict[int, str]:
    """Each unit id of GATS's packaged units list and its code, e.g. ``47`` and ``"KG"``."""
    units = PackagedList.load(PACKAGE, "unitsOfMeasure").records
    return {int(unit["unitOfMeasureId"]): str(unit["unitOfMeasureCode"]) for unit in units}


def compared(beside: Beside, rows: Sequence[Mapping[str, Any]], fixtures: Path) -> list[str]:
    """The lines that set one recording beside its Census answer."""
    records = recorded(beside, fixtures)
    total = len(records)
    names = sorted({str(row.get("CTY_NAME", "")) for row in rows})
    lines = [
        f"{beside.title}: {beside.fixture}, {total} records, beside {beside.answer}"
        f" ({len(rows)} rows, CTY_NAME {', '.join(names) or 'none'})"
    ]
    if not rows:
        lines.append("  the answer is empty: nothing to set beside")
        return lines
    seen = views(beside, rows)
    for view, by_code in seen.items():
        found = sum(1 for record in records if str(record["hS10Code"]) in by_code)
        lines.append(
            f"  {view.strip() or 'all'}: {sum(row['rows'] for row in by_code.values())} rows, "
            f"{len(by_code)} codes, {found} of the {total} records' codes"
        )
    pairs = [(field, beside.census_values) for field in beside.values] + [
        (field, beside.census_quantities) for field in beside.quantities
    ]
    for field, candidates in pairs:
        equal: Counter[str] = Counter()
        for view, by_code in seen.items():
            for record in records:
                row = by_code.get(str(record["hS10Code"]))
                if row is None:
                    continue
                for candidate in candidates:
                    ours, theirs = number(record.get(field)), row.get(candidate)
                    if ours is not None and theirs is not None and ours == theirs:
                        equal[f"{candidate}{view}"] += 1
        shown = ", ".join(f"{name} {count}" for name, count in equal.most_common())
        lines.append(f"  {field} equals, of {total}: {shown or 'none'}")
    codes = unit_codes()
    every = seen[list(seen)[-1]]  # every row of the answer: the sum, or the one view
    for ours_field, theirs_field in UNIT_PAIRS:
        same = 0
        differing: Counter[str] = Counter()
        for record in records:
            row = every.get(str(record["hS10Code"]))
            if row is None:
                continue
            our_unit = codes.get(int(record[ours_field]), f"id {record[ours_field]}")
            their_unit = str(row.get(theirs_field, "")).strip()
            if our_unit == their_unit:
                same += 1
            else:
                differing[f"{our_unit}/{their_unit or '-'}"] += 1
        shown = ", ".join(f"{pair} {count}" for pair, count in differing.most_common(DIFFERING))
        lines.append(
            f"  {ours_field} beside {theirs_field}: {same} the same code"
            + (f"; differing {shown}" if shown else "")
        )
    return lines


def comparison(directory: Path, fixtures: Path = FIXTURES) -> list[str]:
    """Every recording set beside the Census answer kept in ``directory``."""
    lines: list[str] = []
    for beside in BESIDE:
        kept = directory / beside.answer
        if not kept.exists():
            lines.append(f"{beside.title}: {beside.answer} was not kept, nothing to set beside")
            continue
        try:
            rows = table_of(kept.read_bytes())
        except Unreadable as error:
            lines.append(f"{beside.title}: {beside.answer} is unreadable, {error}")
            continue
        lines.extend(compared(beside, rows, fixtures))
    return lines


def compare(directory: Path, fixtures: Path = FIXTURES) -> None:
    """Print the comparison of ``directory`` and write it to its ``comparison.txt``."""
    lines = comparison(directory, fixtures)
    (directory / "comparison.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        say(line)


def main(argv: Sequence[str] | None = None, send: Send | None = None) -> int:
    """Run once, keeping every answer in the folder ``--keep`` names, or compare one kept.

    Args:
        argv: The command line's arguments.
        send: How each request is sent; by default once through a client without a key.
    """
    parser = argparse.ArgumentParser(description="Set Census's figures beside GATS's records.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--keep", type=Path, help="run once, keeping every answer in this folder")
    group.add_argument(
        "--compare", type=Path, help="send nothing; compare the answers kept in this folder"
    )
    args = parser.parse_args(argv)
    if args.compare is not None:
        if not (args.compare / "manifest.tsv").exists():
            raise SystemExit(f"{args.compare} holds no run; nothing was sent")
        compare(args.compare)
        return 0
    args.keep.mkdir(parents=True, exist_ok=True)
    try:
        (args.keep / "manifest.tsv").touch(exist_ok=False)
    except FileExistsError:
        raise SystemExit(f"{args.keep} holds a run already; nothing was sent") from None
    say(
        f"sending at most {LIMIT} requests without a key to api.census.gov, each once: "
        f"{LIMIT} attempts at most"
    )
    run = Run(args.keep, send if send is not None else sender())
    try:
        run.whole()
    except (Stop, XippiosError) as error:
        say(f"stopped with {run.sent} of {LIMIT} requests sent: {error}")
        return 1
    say(f"sent {run.sent} requests")
    compare(args.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
