"""The texts that say what a figure and a code stand for.

Each data task's description, each record's docstring and the README name the unit field of
each quantity and the currency of ``value``, or say "unknown" in that word
(https://github.com/xippios/sdk-usda-gats/issues/26); a dated report under ``docs/reports/``
sets the Census Bureau's figures beside the recorded records, and ``docs/upstream/OBSERVED.md``
notes each finding with its probe, the recordings of the parent and region codes among them
(https://github.com/xippios/sdk-usda-gats/issues/25), and the count of the re-exports' codes
that the recordings hold (https://github.com/xippios/sdk-usda-gats/issues/107). Until the
comparison stands, each test of it is marked to fail, strictly, so that the text that settles
it lifts the mark.
"""

import importlib.util
import inspect
import json
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest
from xippios.core import UpstreamModel
from xippios.core.mcp.server import _description
from xippios.core.testing import load_fixture

from xippios.usda.gats import tasks
from xippios.usda.gats.models import (
    CensusExport,
    CensusImport,
    CustomsDistrictExport,
    CustomsDistrictImport,
    UNTradeRecord,
)

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
CLAUDE = ROOT / "CLAUDE.md"
FIXTURES = ROOT / "tests" / "fixtures"
REPORTS = ROOT / "docs" / "reports"
OBSERVED = ROOT / "docs" / "upstream" / "OBSERVED.md"
SOURCES = ROOT / "src" / "xippios" / "usda" / "gats"

WAITS_FOR_THE_COMPARISON = pytest.mark.xfail(
    strict=True,
    reason="waits for the comparison with the Census Bureau's figures "
    "(https://github.com/xippios/sdk-usda-gats/issues/26)",
)

DATA_TASKS = [
    "get_census_exports",
    "get_census_imports",
    "get_census_reexports",
    "get_census_export_series",
    "get_census_import_series",
    "get_census_reexport_series",
    "get_customs_district_exports",
    "get_customs_district_imports",
    "get_customs_district_reexports",
    "get_customs_district_export_series",
    "get_customs_district_import_series",
    "get_customs_district_reexport_series",
    "get_un_exports",
    "get_un_imports",
    "get_un_reexports",
]
"""The fifteen data tasks, whose records carry quantities and a value."""

RECORDS = [CensusExport, CensusImport, CustomsDistrictExport, CustomsDistrictImport, UNTradeRecord]
"""The records that carry quantities and a value."""

QUANTITIES = {
    "quantity1": "census_uom_id1",
    "quantity2": "census_uom_id2",
    "consumption_quantity1": "census_uom_id1",
    "consumption_quantity2": "census_uom_id2",
}
"""Each quantity a record can carry and the unit field the field names suggest for it."""

VALUES = ("value", "consumption_value", "consumption_cif_value", "cif_value")
"""Each value a record can carry."""

UNSTATED = ("names no currency", "which unit is not documented")
"""What the texts say today, and none says once the comparison stands."""

CURRENCY = re.compile(r"\bdollars?\b|\bUSD\b|\bunknown\b")
"""How a text names the currency of a value, or says that it is unknown."""

RECORDINGS = [
    "get_census_import/Y1_2026_8.json",
    "get_census_re_exports/Y1_2026_8.json",
    "get_customs_districts_imports/Y1_2026_8.json",
    "get_census_exports/CK_2026_8.json",
    "get_census_exports/KT_2026_8.json",
    "get_census_exports/05_2026_8.json",
    "get_census_exports/13_2026_8.json",
    "get_census_exports/16_2026_8.json",
]
"""The recordings of the parent and region codes, under ``tests/fixtures/``."""

RE_EXPORTS = ("get_census_re_exports", "get_customs_districts_re_exports")
"""The wrappers whose recorded answers hold re-exports by HS10 code."""

COMMODITIES = "get_commodities/all.json"
"""The recorded HS10 list, which the package does not ship."""

AGGREGATES = (
    "aggregate of its children",
    "answers for its children",
    "answer for its children",
    "for their children",
)
"""How a text took a parent for the sum of its children, which no recording shows."""

ALIKE = re.compile(r"sum of (?:the|its) children(?:'s)?(?! recorded)[^.;]*\balike\b")
"""A text that has a parent's answer match the sum of all its children, not of those recorded."""


def probe() -> ModuleType:
    """The script that reads the Census Bureau's figures, for its requests."""
    spec = importlib.util.spec_from_file_location(
        "probe_census_figures_texts", ROOT / "scripts" / "probe_census_figures.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def attributes(model: type[UpstreamModel]) -> dict[str, str]:
    """Each attribute of a model's docstring and its text, its lines joined."""
    doc = inspect.getdoc(model) or ""
    section = doc.split("Attributes:", 1)[1]
    entries = re.split(r"\n    (?=\w+: )", "\n" + section)
    found: dict[str, str] = {}
    for entry in entries:
        name, _, text = entry.strip().partition(": ")
        if name:
            found[name] = " ".join(text.split())
    return found


def test_the_fifteen_data_tasks_are_the_tasks_whose_records_carry_figures() -> None:
    """Every data task stays under the family check's 1,000 characters, so a word added to
    one replaces another."""
    assert set(DATA_TASKS) <= set(tasks.__all__)
    for name in DATA_TASKS:
        assert len(_description(getattr(tasks, name))) < 1_000, name


@WAITS_FOR_THE_COMPARISON
@pytest.mark.parametrize("name", DATA_TASKS)
def test_each_data_task_names_the_unit_of_each_quantity_and_the_currency(name: str) -> None:
    """The description names the unit field of ``quantity1`` and of ``quantity2`` and the
    currency of ``value``, or says "unknown"."""
    description = _description(getattr(tasks, name))
    assert not [said for said in UNSTATED if said in description]
    assert ("census_uom_id1" in description and "census_uom_id2" in description) or (
        "unknown" in description
    )
    assert CURRENCY.search(description)


@WAITS_FOR_THE_COMPARISON
@pytest.mark.parametrize("model", RECORDS, ids=[model.__name__ for model in RECORDS])
def test_each_record_names_the_unit_of_each_quantity_and_the_currency(
    model: type[UpstreamModel],
) -> None:
    """Each quantity's attribute names its unit field or says "unknown", and each value's
    names its currency or says "unknown"."""
    doc = inspect.getdoc(model) or ""
    assert not [said for said in UNSTATED if said in doc.lower()]
    texts = attributes(model)
    for quantity, unit in QUANTITIES.items():
        if quantity in texts:
            assert unit in texts[quantity] or "unknown" in texts[quantity], quantity
    for value in VALUES:
        if value in texts:
            assert CURRENCY.search(texts[value]), value


@WAITS_FOR_THE_COMPARISON
def test_the_readme_names_the_unit_of_each_quantity_and_the_currency() -> None:
    """A paragraph of the README names the unit fields of the quantities and the currency of
    ``value``, or says "unknown"."""
    paragraphs = README.read_text(encoding="utf-8").split("\n\n")
    assert [
        paragraph
        for paragraph in paragraphs
        if "`quantity1`" in paragraph
        and ("`census_uom_id1`" in paragraph or "unknown" in paragraph)
        and CURRENCY.search(paragraph)
    ]


@WAITS_FOR_THE_COMPARISON
def test_a_dated_report_sets_the_census_figures_beside_the_records() -> None:
    """A report under ``docs/reports/``, named and headed by its day, holds each request the
    probe sent, names each recording compared and sets the unit ids beside Census's units,
    as the probe's comparison writes them."""
    script = probe()
    reports = [path for path in REPORTS.glob("*.md") if path.name != "README.md"]
    named = [path for path in reports if re.match(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md$", path.name)]
    texts = [path.read_text(encoding="utf-8") for path in named]
    found = [
        text
        for text in texts
        if all(
            request.url in text or request.url.replace("%2C", ",") in text
            for request in script.REQUESTS
        )
        and all(beside.fixture in text for beside in script.BESIDE)
        and "censusUOMId1 beside UNIT_QY1" in text
    ]
    assert len(found) == 1
    (text,) = found
    assert re.match(r"# .+, \d{4}-\d{2}-\d{2}\n", text)
    assert "\n## Basis\n" in text


def test_the_observed_notes_name_each_probe() -> None:
    """``docs/upstream/OBSERVED.md`` names the Census Bureau's API as a probe and each new
    recording as a sample."""
    text = OBSERVED.read_text(encoding="utf-8")
    assert "api.census.gov" in text
    assert [name for name in RECORDINGS if f"tests/fixtures/{name}" not in text] == []


def recorded(name: str) -> list[dict[str, object]]:
    """The records of the answer recorded as ``name`` under ``tests/fixtures/``."""
    records: list[dict[str, object]] = json.loads(load_fixture(FIXTURES / name).response.body)
    return records


def test_the_note_on_the_re_exports_codes_counts_the_recordings() -> None:
    """The note "The re-exports' codes are export codes" names every recorded re-export answer
    as a sample and gives the number of distinct HS10 codes they hold, each listed under
    product type ``"X"`` in the recorded HS10 list, so a further recording asks for the note
    again (https://github.com/xippios/sdk-usda-gats/issues/107)."""
    answers = [
        path.relative_to(FIXTURES).as_posix()
        for wrapper in RE_EXPORTS
        for path in (FIXTURES / wrapper).glob("*.json")
    ]
    codes = {record["hS10Code"] for name in answers for record in recorded(name)}
    exports = {r["hS10Code"] for r in recorded(COMMODITIES) if r["productType"] == "X"}
    assert codes - exports == set()
    _, _, rest = OBSERVED.read_text(encoding="utf-8").partition(
        "\n### The re-exports' codes are export codes\n"
    )
    said, _, probed = rest.partition("\n#")[0].partition("\nProbe: ")
    assert sorted(re.findall(r"`tests/fixtures/([^`]+)`", probed)) == sorted(
        [*answers, COMMODITIES]
    )
    assert str(len(codes)) in re.findall(r"\b\d+\b", said)


def test_no_text_takes_a_parent_for_the_sum_of_its_children() -> None:
    """No recording shows a parent answering the sum of its children, so no docstring, the
    README, ``CLAUDE.md`` nor a note says so; each flow's answer is stated as recorded
    (https://github.com/xippios/sdk-usda-gats/issues/25,
    https://github.com/xippios/sdk-usda-gats/issues/89)."""
    texts = {path: path.read_text(encoding="utf-8") for path in SOURCES.glob("*.py")}
    texts[README] = README.read_text(encoding="utf-8")
    texts[CLAUDE] = CLAUDE.read_text(encoding="utf-8")
    texts[OBSERVED] = OBSERVED.read_text(encoding="utf-8")
    said = {
        f"{path.relative_to(ROOT)}: {phrase}"
        for path, text in texts.items()
        for phrase in AGGREGATES
        if phrase in " ".join(text.split())
    }
    assert said == set()


def test_no_text_sets_a_sum_over_a_child_not_recorded_beside_an_answer() -> None:
    """``AS`` (Australia) has five children, and ``HM`` (Heard Island and McDonald Islands)
    answered nothing on record, so a text that sets ``AS``'s answer beside a sum names the sum
    of the children recorded (https://github.com/xippios/sdk-usda-gats/issues/25)."""
    children = [c.country_code for c in tasks.list_countries(country_parent_code="AS").data]
    unrecorded = [
        code
        for code in children
        if code != "AS" and not (FIXTURES / "get_census_exports" / f"{code}_2026_8.json").exists()
    ]
    assert unrecorded == ["HM"]
    paths = [*SOURCES.glob("*.py"), README, CLAUDE, OBSERVED, *REPORTS.glob("*.md")]
    said = {
        f"{path.relative_to(ROOT)}: {match}"
        for path in paths
        for match in ALIKE.findall(" ".join(path.read_text(encoding="utf-8").split()))
    }
    assert said == set()
