"""The packaged lists, the enum rendered from them and the argument checks of the data tasks."""

import json
from collections.abc import Callable
from datetime import datetime
from enum import IntEnum
from pathlib import Path

import pytest
from xippios.core import InvalidRequestError, PackagedCodes, PackagedList, UnknownCode, parse
from xippios.core.http import status_for
from xippios.core.testing import load_fixture

from xippios.usda.gats import enums, params
from xippios.usda.gats.errors import HS6_REASON, REPORTER_REASON, UN_PARTNER_REASON
from xippios.usda.gats.models import Country, UnitOfMeasure
from xippios.usda.gats.params import (
    HS6_CODES,
    PACKAGE,
    PACKAGED_LISTS,
    closest_hs6_codes,
    leaf_last_month,
    leaf_note,
    shared_three_letter_code,
    validate_country_code,
    validate_customs_district_id,
    validate_hs6_prefix,
    validate_hs10_code,
    validate_month,
    validate_statistical_year_month,
    validate_year,
)

FIXTURES = Path(__file__).parent / "fixtures"
COUNTRIES_TASK = "list_countries (over MCP, the tool usda_gats_list_countries)"
DISTRICTS_TASK = "list_customs_districts (over MCP, the tool usda_gats_list_customs_districts)"
HS6_TASK = "list_hs6_commodities (over MCP, the tool usda_gats_list_hs6_commodities)"
"""The list task a refusal names, with its MCP tool, since an agent calls the tool
(conventions §8, https://github.com/xippios/sdk-core/issues/111)."""
OUT_OF_DATE = "If upstream added it since, the packaged list is out of date."
"""``UnknownCode``'s closing sentence from core 0.4.0, which names no maintainers' command
(https://github.com/xippios/sdk-core/issues/111)."""


PACKAGED = [
    ("regions", "GATSData_GetRegions", "get_regions", "2026-10-28T19:22:39Z", 15),
    ("countries", "GATSData_GetCountries", "get_countries", "2026-10-28T19:22:40Z", 322),
    (
        "HS6Commodities",
        "GATSData_GetHS6Commodities",
        "get_hs6_commodities",
        "2026-10-28T19:22:42Z",
        2909,
    ),
    (
        "unitsOfMeasure",
        "GATSData_GetUnitsOfMeasure",
        "get_units_of_measure",
        "2026-10-28T19:22:43Z",
        108,
    ),
    (
        "customsDistricts",
        "GATSData_GetCustomsDistricts",
        "get_customs_districts",
        "2026-10-28T19:22:42Z",
        53,
    ),
]
FETCHED = {name: datetime.fromisoformat(fetched) for name, _, _, fetched, _ in PACKAGED}
"""When the packaged lists were fetched: the UTC time of each list's fetch to the second,
as the refresh of 2026-10-28 wrote it with ``PackagedList.write`` (conventions §3)."""


def test_five_lists_are_packaged_under_upstreams_names() -> None:
    """In the snapshot's order; the HS10 list is not packaged, ``list_commodities`` fetches
    it live."""
    assert PACKAGED_LISTS == (
        "regions",
        "countries",
        "HS6Commodities",
        "unitsOfMeasure",
        "customsDistricts",
    )
    assert [name for name, *_ in PACKAGED] == list(PACKAGED_LISTS)
    assert "commodities" not in PACKAGED_LISTS


@pytest.mark.parametrize(
    ("name", "endpoint", "wrapper", "fetched", "count"),
    PACKAGED,
    ids=[name for name, *_ in PACKAGED],
)
def test_each_packaged_list_is_its_recorded_answer_verbatim(
    name: str, endpoint: str, wrapper: str, fetched: str, count: int
) -> None:
    """Written by ``scripts/refresh_reference.py`` from upstream's answer of 2026-10-28,
    which held the recorded answer's records: the same records, field for field, in
    upstream's field order and record order; ``fetched`` is the UTC time of that fetch,
    to the second."""
    packaged = PackagedList.load(PACKAGE, name)
    assert (packaged.param, packaged.endpoint) == (name, endpoint)
    assert packaged.fetched == datetime.fromisoformat(fetched) == FETCHED[name]
    fixture = load_fixture(FIXTURES / wrapper / "all.json")
    recorded = json.loads(fixture.response.body)
    assert len(packaged.records) == count
    assert packaged.records == recorded
    assert [list(r) for r in packaged.records] == [list(r) for r in recorded], "field order"


def test_the_countries_list_is_packaged_and_parses() -> None:
    packaged = PackagedList.load(PACKAGE, "countries")
    assert (packaged.param, packaged.endpoint) == ("countries", "GATSData_GetCountries")
    assert packaged.fetched == FETCHED["countries"]
    countries = parse(
        list[Country], packaged.records, source="usda-gats", endpoint="GATSData_GetCountries"
    )
    assert len(countries) == 322
    china = next(c for c in countries if c.country_code == "CH")
    assert (china.country_name, china.iso3_code, china.region_code) == ("China", "CHN", "R40")
    assert all(len(c.country_code) == 2 for c in countries)


def test_the_hs10_list_has_no_packaged_file() -> None:
    with pytest.raises(FileNotFoundError):
        PackagedList.load(PACKAGE, "commodities")  # the HS10 list is fetched live


def test_units_of_measure_render_one_int_enum() -> None:
    """``unitOfMeasureId`` to ``unitOfMeasureName``, ids 0 to 107: a member equals the id
    in upstream's data, and the name ``"Crates"`` of ids 33 and 105 gets ``_<id>``."""
    assert enums.__all__ == ["UnitOfMeasureId"]
    unit = enums.UnitOfMeasureId
    assert issubclass(unit, IntEnum)
    assert [member.value for member in unit] == list(range(108))
    assert unit.KILOGRAMS.value == 47
    assert unit(47) is unit.KILOGRAMS
    assert (unit.NONE, unit.NUMBERS, unit.METRIC_TONS) == (0, 78, 70)
    assert (unit.CRATES_33, unit.CRATES_105) == (33, 105)
    assert not hasattr(unit, "CRATES")
    assert unit._1_000_UNITS.value == 60, (
        "a name that starts with a digit gets a leading underscore"
    )
    assert unit.OZONE_DEPLETION_EQUIVALENT.value == 107
    packaged = PackagedList.load(PACKAGE, "unitsOfMeasure")
    assert {r["unitOfMeasureId"] for r in packaged.records} == {m.value for m in unit}
    kilograms = packaged.records[47]
    assert kilograms["unitOfMeasureId"] == unit.KILOGRAMS, "an IntEnum equals upstream's int"
    assert UnitOfMeasure.model_validate(kilograms).unit_of_measure_id == unit.KILOGRAMS
    assert unit.__doc__ == "Values of ``unitOfMeasureId`` (fetched 2026-10-28)."


def test_the_rendered_module_is_ascii() -> None:
    """Committed as formatted: ASCII-only, as core's ``render_enums`` writes it
    (sdk-core ADR-0031)."""
    source = Path(enums.__file__).read_text(encoding="utf-8")
    assert source.isascii()
    assert source.startswith(
        '"""Enums of the packaged lists, generated by scripts/refresh_reference.py; '
    )


@pytest.mark.parametrize("code", ["CH", "MX", "BV", "01", "GE"])
def test_listed_partner_codes_pass(code: str) -> None:
    """``BV`` (Bouvet Island) is listed without trade; ``GE`` was discontinued in 199009
    and still passes here: the months before it may hold its trade, and the tasks answer
    the months after it with an empty list and ``leaf_note``."""
    assert validate_country_code(code, "partner_code") == code


def test_the_recorded_unknown_partner_is_refused_without_a_close_code() -> None:
    """``ZZ``, which GATS answers with ``[]`` (``unknown_partner.json``): no listed code is
    close by difflib's measure, so the message names two examples instead."""
    with pytest.raises(UnknownCode) as info:
        validate_country_code("ZZ", "partner_code")
    error = info.value
    assert isinstance(error, InvalidRequestError)
    assert status_for(error) == 422
    assert (error.param, error.value, error.list_name, error.fetched) == (
        "partner_code",
        "ZZ",
        "countries",
        FETCHED["countries"],
    )
    assert error.closest == ()
    assert error.message.startswith(
        "'ZZ' is not a partner_code in the packaged countries list (fetched 2026-10-28)."
    )
    assert 'e.g. "CH" (China), "MX" (Mexico)' in error.message
    assert f"{COUNTRIES_TASK} lists the packaged ones and searches them by name, ISO or GENC" in (
        error.message
    )
    assert "Did you mean" not in error.message
    assert "GATS answers an unknown partner code with an empty result" in error.message
    assert error.message.endswith(OUT_OF_DATE)
    assert "/refresh-reference-data" not in error.message


@pytest.mark.parametrize(
    ("value", "closest"),
    [("ch", ("CH", "China")), ("China", ("CH", "China")), ("mexico", ("MX", "Mexico"))],
)
def test_an_unknown_code_names_the_closest_known_ones(value: str, closest: tuple[str, str]) -> None:
    with pytest.raises(UnknownCode) as info:
        validate_country_code(value, "partner_code")
    assert info.value.closest[0] == closest
    assert len(info.value.closest) <= 3
    assert f"Did you mean {closest[0]} ({closest[1]})" in info.value.message


@pytest.mark.parametrize(
    ("value", "meant"),
    [
        ("CHN", "CH (China)"),
        ("chn", "CH (China)"),
        (" Chn ", "CH (China)"),
        ("USA", "US (United States)"),
        ("DEU", "GM (Germany), GE (Germany, Federal Republic (Former))"),
        ("CHE", "SR (Switzerland), SZ (Switzerland)"),
    ],
)
def test_an_iso_or_genc_code_is_refused_naming_its_partner_codes_alone(
    value: str, meant: str
) -> None:
    """An ``isO3Code`` or ``gencCode`` is no code of GATS's own, whatever its list holds by now,
    so core's ``hints`` explain it: the refusal names the codes it leads to and no other, where
    ``CHN`` named ``CN`` (Comoros) too, which is close by its letters, and leaves out that the
    packaged list may be out of date (sdk-core ADR-0045, decision 3). ``CHE`` is the ISO code of
    two Switzerland codes; the current one, ``SR``, comes before ``SZ``, discontinued in
    198712. The value is read as core reads it, stripped and without case."""
    with pytest.raises(UnknownCode) as info:
        validate_country_code(value, "partner_code")
    assert info.value.closest == ()
    assert (
        "Nothing was sent. It is an ISO or GENC code, and GATS's country codes are its own. Did "
        f"you mean {meant}? "
    ) in info.value.message
    assert OUT_OF_DATE not in info.value.message


def test_three_blanks_are_no_iso_code() -> None:
    """Three records carry ``isO3Code`` ``"   "``; three spaces lead to none of them."""
    packaged = PackagedList.load(PACKAGE, "countries")
    blank = [r["countryCode"] for r in packaged.records if r["isO3Code"] == "   "]
    assert blank == ["18", "MQ", "WQ"]
    with pytest.raises(UnknownCode) as info:
        validate_country_code("   ", "partner_code")
    assert not {code for code, _ in info.value.closest} & set(blank)


@pytest.mark.parametrize("value", [1, None, ("CH",)])
def test_a_partner_code_that_is_not_text_is_refused(value: object) -> None:
    with pytest.raises(InvalidRequestError, match="partner_code must be a two-character") as info:
        validate_country_code(value, "partner_code")  # type: ignore[arg-type]
    assert not isinstance(info.value, UnknownCode)
    assert f"{COUNTRIES_TASK} lists them" in info.value.message


def test_a_leaf_after_its_month_is_noted_in_every_word_of_the_former_refusal() -> None:
    """``D1`` (Denmark) reads ``discontinuedOn`` ``"198712"`` and is no other code's
    parent: the check passes it, ``leaf_last_month`` names its last month, and
    the note of the empty answer keeps every word of the refusal it replaced, its month,
    its parent where it has one and the listed codes of the same name, but for what the
    task answers (https://github.com/xippios/sdk-usda-gats/issues/57, part 7, way P2)."""
    assert validate_country_code("D1", "partner_code") == "D1"
    assert leaf_last_month("D1") == "198712"
    assert leaf_note("D1", [(2026, 8)], whole=True) == (
        "partner_code 'D1' (Denmark) was discontinued in 198712 (discontinuedOn in "
        "GATS's countries list, packaged, fetched 2026-10-28) and is no other code's parent: "
        "it holds no trade after that month, so 2026-08 (202608) answers the empty list. "
        "Nothing was sent. Listed under the same name: 9U, DA (discontinued 198712)."
    )


def test_a_leaf_note_names_its_parent_code() -> None:
    """``GE`` (Germany, Federal Republic (Former)), discontinued in 199009, is a child of
    ``GM`` (Germany), which the note names as accepted for every month."""
    assert leaf_note("GE", [(2026, 8)], whole=True) == (
        "partner_code 'GE' (Germany, Federal Republic (Former)) was discontinued in 199009 "
        "(discontinuedOn in GATS's countries list, packaged, fetched 2026-10-28) and is no "
        "other code's parent: it holds no trade after that month, so 2026-08 (202608) answers "
        "the empty list. Nothing was sent. Its parent code GM (Germany) is accepted for every "
        "month. No other listed "
        f"code carries the name 'Germany, Federal Republic (Former)'; {COUNTRIES_TASK} "
        "searches them."
    )
    assert leaf_last_month("GM") is None, "a current parent"


@pytest.mark.parametrize("parent", [None, "", "QQ", "GE"], ids=["null", "empty", "unlisted", "own"])
def test_a_leaf_note_names_no_parent_the_list_does_not_hold(
    monkeypatch: pytest.MonkeyPatch, parent: str | None
) -> None:
    """A refreshed list may give a leaf no ``countryParentCode``, or one it does not list:
    the note then names no parent and never fails on the lookup."""
    countries = params._countries()
    parents = params._parent_codes()
    changed = {**countries, "GE": {**countries["GE"], "countryParentCode": parent}}
    monkeypatch.setattr(params, "_countries", lambda: changed)
    monkeypatch.setattr(params, "_parent_codes", lambda: parents)
    note = leaf_note("GE", [(2026, 8)], whole=True)
    assert "parent code" not in note
    assert "None" not in note
    assert note.endswith(
        "answers the empty list. Nothing was sent. No other listed code carries the name "
        f"'Germany, Federal Republic (Former)'; {COUNTRIES_TASK} searches them."
    )


def test_a_series_leaf_note_names_the_months_it_passed_over() -> None:
    """A series names the leaf's months after its last as one run, the months a range
    holds after it: those it did not request beside the months it did, or every month of
    a range that starts after it, when nothing was sent."""
    within = leaf_note("D1", [(1988, 1)], whole=False)
    assert "so 1988-01 (198801) adds no rows and was not requested. Listed under" in within
    assert "Nothing was sent." not in within
    two = leaf_note("D1", [(1988, 1), (1988, 2)], whole=False)
    assert "so 1988-01 (198801) to 1988-02 (198802) add no rows and were not requested." in two
    whole = leaf_note("D1", [(2026, 6), (2026, 7), (2026, 8)], whole=True)
    assert "so 2026-06 (202606) to 2026-08 (202608) answer the empty list. Nothing was sent." in (
        whole
    )


@pytest.mark.parametrize("code", ["SZ", "AS", "Y1"])
def test_a_discontinued_parent_passes_for_a_current_month(code: str) -> None:
    """``SZ`` (Switzerland, 198712), ``AS`` (Australia, 198712) and ``Y1``
    (Leeward-Windward Islands, 198801) are parents and pass for 2026-08, with no last
    month: the rule accepts every parent by decision. Two were recorded: ``Y1`` as the sum
    of its children would answer (``Y1_2026_8.json``, holding every HS10 code of
    ``AC_2026_8.json`` at no lower a value), ``AS`` with the records of ``A2`` apart from
    the code while ``NF`` was empty; ``SZ`` was not."""
    assert validate_country_code(code, "partner_code") == code
    assert leaf_last_month(code) is None


def test_a_code_that_gats_added_since_has_no_last_month() -> None:
    """A code of GATS's own list alone, which a look-up admitted, has no packaged record: it
    counts as no discontinued leaf, and the Census tasks request its months as they request a
    current code's (sdk-core ADR-0074)."""
    assert leaf_last_month("Q9") is None


def test_a_leaf_note_says_what_was_looked_up_in_place_of_nothing_sent() -> None:
    """A customs district that the packaged list lacks is looked up before the leaf's month is
    answered, so ``Nothing was sent.`` is then untrue (conventions §5)."""
    looked_up = "The call looked up customs district 62 in GATS's own list of customsDistricts. "
    note = leaf_note("D1", [(2026, 8)], whole=True, looked_up=looked_up)
    assert f"answers the empty list. {looked_up}No data was requested. Listed under" in note
    assert "Nothing was sent." not in note
    passed = leaf_note("D1", [(1988, 1)], whole=False, looked_up=looked_up)
    assert passed == leaf_note("D1", [(1988, 1)], whole=False)


@pytest.mark.parametrize(
    ("code", "year", "month"),
    [("D1", 1987, 12), ("D1", 1987, 6), ("D1", 1967, 1), ("CH", 2026, 8), ("SR", 1980, 1)],
)
def test_a_month_at_or_before_the_discontinuation_passes(code: str, year: int, month: int) -> None:
    """The ``discontinuedOn`` month itself passes; a current code has no last month."""
    last = leaf_last_month(code)
    assert last is None or f"{year:04d}{month:02d}" <= last


def test_the_codes_of_the_same_name_carry_their_own_discontinuation() -> None:
    assert leaf_note("D1", [(1988, 1)], whole=True).endswith(
        "Listed under the same name: 9U, DA (discontinued 198712)."
    )
    germany = leaf_note("GE", [(1990, 10)], whole=True)
    assert "discontinued in 199009" in germany
    assert germany.endswith(
        "No other listed code carries the name 'Germany, Federal Republic (Former)'; "
        f"{COUNTRIES_TASK} searches them."
    )


def test_discontinuation_months_compare_as_upstream_writes_them() -> None:
    """``YS`` (Yemen (Aden)) reads ``"199091"``, no month: as six-digit text it sorts after
    every month of 1990 and before 1991's."""
    last = leaf_last_month("YS")
    assert last == "199091"
    assert "199012" <= last < "199101"
    assert "discontinued in 199091 " in leaf_note("YS", [(1991, 1)], whole=True)
    assert " 1991-01 (199101) answers the empty list" in leaf_note("YS", [(1991, 1)], whole=True)


def _parents_and_leaves() -> tuple[set[str], set[str]]:
    """The packaged list's parents (codes another record names as its
    ``countryParentCode``) and its leaves (discontinued codes that are nobody's parent)."""
    records = PackagedList.load(PACKAGE, "countries").records
    parents = {
        str(r["countryParentCode"]) for r in records if r["countryParentCode"] != r["countryCode"]
    }
    leaves = {str(r["countryCode"]) for r in records if r["discontinuedOn"]} - parents
    return parents, leaves


def test_the_packaged_list_has_21_parents_and_7_discontinued_leaves() -> None:
    parents, leaves = _parents_and_leaves()
    assert len(parents) == 21
    assert leaves == {"D1", "DA", "GC", "GE", "RB", "YE", "YS"}
    packaged = PackagedList.load(PACKAGE, "countries")
    ended = {str(r["countryCode"]) for r in packaged.records if r["discontinuedOn"]}
    assert len(ended) == 26
    assert len(ended & parents) == 19
    assert parents - ended == {"GM", "YM"}, "two parents are current"


def test_every_discontinued_leaf_has_its_last_month_and_no_parent_has_one() -> None:
    parents, leaves = _parents_and_leaves()
    packaged = PackagedList.load(PACKAGE, "countries")
    for record in packaged.records:
        code, ended = str(record["countryCode"]), record["discontinuedOn"]
        assert validate_country_code(code, "partner_code") == code, code
        assert leaf_last_month(code) == (str(ended) if code in leaves else None), code
    for code in parents:
        assert leaf_last_month(code) is None, code


@pytest.mark.parametrize("district", [0, 1, 10, 52, 99])
def test_listed_customs_districts_pass(district: int) -> None:
    assert validate_customs_district_id(district) == district


@pytest.mark.parametrize(
    ("district", "closest"),
    [
        (12, [(11, "PHILADELPHIA, PA."), (13, "BALTIMORE, MD."), (10, "NEW YORK, N.Y.")]),
        (
            100,
            [
                (99, "MILITARY SHIPMENTS"),
                (80, "MAIL SHIPMENTS"),
                (70, "SHIPMENTS UNDER $251"),
            ],
        ),
        (-1, [(0, "Z UNKNOW CDIST CODES"), (1, "PORTLAND,MAINE"), (2, "ST.ALBANS, VT.")]),
    ],
)
def test_an_unknown_customs_district_names_the_nearest_ids(
    district: int, closest: list[tuple[int, str]]
) -> None:
    """``UnknownCode``'s wording serves the district list too: the parameter, the list,
    the nearest listed ids with their names, why it is refused."""
    with pytest.raises(UnknownCode) as info:
        validate_customs_district_id(district)
    error = info.value
    assert status_for(error) == 422
    assert (error.param, error.value, error.list_name, error.fetched) == (
        "customs_district_id",
        district,
        "customsDistricts",
        FETCHED["customsDistricts"],
    )
    assert list(error.closest) == closest
    assert error.message.startswith(
        f"{district} is not a customs_district_id in the packaged customsDistricts list "
        "(fetched 2026-10-28). Nothing was sent. Did you mean "
    )
    assert f"{DISTRICTS_TASK} lists the packaged ids" in error.message
    assert "partner code" not in error.message, "the partner reason is the countries list's"
    assert error.message.endswith(OUT_OF_DATE)


@pytest.mark.parametrize("district", [True, "10", 10.0, None])
def test_a_customs_district_that_is_not_an_integer_is_refused(district: object) -> None:
    with pytest.raises(InvalidRequestError, match="customs_district_id must be an integer") as info:
        validate_customs_district_id(district)  # type: ignore[arg-type]
    assert not isinstance(info.value, UnknownCode)
    assert info.value.message.endswith(f"{DISTRICTS_TASK} lists them.")


def test_every_recorded_partner_is_listed() -> None:
    """The partners of the recorded Census answers are in the packaged list; the probe's
    ``ZZ`` is not."""
    packaged = PackagedList.load(PACKAGE, "countries")
    codes = {record["countryCode"] for record in packaged.records}
    for endpoint, case in [
        ("get_census_exports", "CH_2026_8"),
        ("get_census_import", "CH_2026_8"),
    ]:
        records = json.loads(load_fixture(FIXTURES / endpoint / f"{case}.json").response.body)
        assert {r["countryCode"] for r in records} <= codes, case
    assert "BV" in codes
    assert "ZZ" not in codes


@pytest.mark.parametrize("year", [2026, 1967, 1000, 9999])
def test_four_digit_years_pass(year: int) -> None:
    assert validate_year(year) == year


@pytest.mark.parametrize("year", [26, 999, 10000, -2026, True, "2026", 2026.0])
def test_other_years_are_refused(year: object) -> None:
    with pytest.raises(InvalidRequestError, match="four-digit year such as 2026"):
        validate_year(year)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["2026", "1967", "1000", "9999", "202608", "196701", "202512"])
def test_a_year_or_a_month_of_statistical_year_month_passes(value: str) -> None:
    """``statistical_year_month`` is a prefix of ``statisticalYearMonth``'s six digits that
    names one year or one month."""
    assert validate_statistical_year_month(value) == value


@pytest.mark.parametrize(
    "value",
    [2026, 202608, "26", "202", "20260", "2026081", "0999", "202600", "202613", "2026-08", " 2026"],
)
def test_another_statistical_year_month_is_refused(value: object) -> None:
    with pytest.raises(InvalidRequestError) as info:
        validate_statistical_year_month(value)  # type: ignore[arg-type]
    assert not isinstance(info.value, UnknownCode)
    assert info.value.message == (
        'statistical_year_month must be a year as four digits, such as "2026", or a month as '
        f'six, such as "202608", as text, got {value!r}. Nothing was sent.'
    )


@pytest.mark.parametrize("month", range(1, 13))
def test_months_1_to_12_pass(month: int) -> None:
    assert validate_month(month) == month


@pytest.mark.parametrize("month", [0, 13, -1, 100, True, "8", 8.0])
def test_other_months_are_refused(month: object) -> None:
    """Month 0 and 13 are the recorded empty 404s (``month_0.json``, ``month_13.json``)."""
    with pytest.raises(InvalidRequestError, match="month must be a whole number from 1") as info:
        validate_month(month)  # type: ignore[arg-type]
    assert "month 0 and month 13 with HTTP 404" in info.value.message


@pytest.mark.parametrize("code", ["0103910000", "0201", "02", "0", "9999999999"])
def test_hs10_codes_and_prefixes_pass(code: str) -> None:
    assert validate_hs10_code(code) == code


@pytest.mark.parametrize(
    "code",
    [
        "",
        "01039100001",
        "02.01",
        " 02",
        "02 ",
        "ab",
        "\N{FULLWIDTH DIGIT ZERO}\N{FULLWIDTH DIGIT TWO}",
        "\N{SUPERSCRIPT TWO}",
        2,
    ],
)
def test_other_hs10_filters_are_refused(code: object) -> None:
    """Too long, punctuation, spaces, letters, full-width or superscript digits, a number."""
    with pytest.raises(InvalidRequestError, match="hs10_code must be 1 to 10 digits as text"):
        validate_hs10_code(code)  # type: ignore[arg-type]


def _fixture_records(endpoint: str, case: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = json.loads(
        load_fixture(FIXTURES / endpoint / f"{case}.json").response.body
    )
    return records


UN_DATA = [
    ("get_un_trade_exports", "IC_2019"),
    ("get_un_trade_imports", "TP_2019"),
    ("get_un_trade_re_exports", "MC_2019"),
]
UN_RELEASES = [
    "get_un_trade_export_data_release_info",
    "get_un_trade_import_data_release_info",
]


@pytest.mark.parametrize("code", ["IC", "TP", "MC", "AS", "NO", "15"])
def test_listed_reporter_codes_pass(code: str) -> None:
    """``AS`` (Australia) and ``NO`` (Norway) were discontinued in 198712 and pass: the UN
    Trade check is membership only."""
    assert validate_country_code(code, "reporter_code", reason=REPORTER_REASON) == code


def test_an_unknown_reporter_names_the_parameter_and_its_own_reason() -> None:
    """``ZZ``, which GATS answers with ``[]`` (``unknown_reporter.json``)."""
    with pytest.raises(UnknownCode) as info:
        validate_country_code("ZZ", "reporter_code", reason=REPORTER_REASON)
    error = info.value
    assert status_for(error) == 422
    assert (error.param, error.value, error.list_name) == ("reporter_code", "ZZ", "countries")
    assert error.closest == ()
    assert error.message.startswith(
        "'ZZ' is not a reporter_code in the packaged countries list (fetched 2026-10-28)."
    )
    assert "GATS's country codes are its own" in error.message
    assert REPORTER_REASON in error.message
    assert "partner" not in error.message
    with pytest.raises(UnknownCode, match=r"Did you mean IC \(Iceland\)"):
        validate_country_code("ISL", "reporter_code", reason=REPORTER_REASON)
    with pytest.raises(InvalidRequestError, match="reporter_code must be a two-character") as text:
        validate_country_code(None, "reporter_code")  # type: ignore[arg-type]
    assert not isinstance(text.value, UnknownCode)


def test_the_membership_check_names_the_parameter_it_was_given_as() -> None:
    """One check, three uses: the Census partner, the UN Trade reporter and the UN Trade
    partner filter, each refusal naming its parameter and its reason."""
    filter_ = "partner_country_code"
    assert validate_country_code("US", filter_, reason=UN_PARTNER_REASON) == "US"
    with pytest.raises(UnknownCode) as info:
        validate_country_code("ZZ", filter_, reason=UN_PARTNER_REASON)
    assert info.value.message.startswith(
        "'ZZ' is not a partner_country_code in the packaged countries"
    )
    assert info.value.message.endswith(f"{UN_PARTNER_REASON} {OUT_OF_DATE}")
    with pytest.raises(UnknownCode) as census:
        validate_country_code("ZZ", "partner_code")
    assert "GATS answers an unknown partner code with an empty result" in census.value.message
    with pytest.raises(UnknownCode) as close:
        validate_country_code("AUS", "reporter_code", reason=REPORTER_REASON)
    assert "Did you mean A2 (Australia), AS (Australia)?" in close.value.message, (
        "the current code first, as for every ISO code"
    )


def _shared_groups() -> dict[str, list[str]]:
    """Every ISO or GENC code of the packaged countries list that several codes share."""
    groups: dict[str, list[str]] = {}
    for record in PackagedList.load(PACKAGE, "countries").records:
        for field in ("isO3Code", "gencCode"):
            three = record[field]
            if isinstance(three, str) and len(three.strip()) == 3:
                codes = groups.setdefault(three, [])
                if record["countryCode"] not in codes:
                    codes.append(str(record["countryCode"]))
    return {three: codes for three, codes in groups.items() if len(codes) > 1}


def _reporters(endpoint: str) -> set[str]:
    return {str(r["reporterCode"]) for r in _fixture_records(endpoint, "all")}


def test_the_un_release_lists_show_no_rule_for_codes_sharing_an_iso_code() -> None:
    """Which of the codes sharing an ISO or GENC code report UN Trade data, by the two
    recorded release lists (2026-10-26): a parent code and never its same-name child for
    Australia, Norway, New Zealand, Israel, Italy and the Netherlands Antilles, but the
    child and never the parent for France, Switzerland and Ethiopia, and both, for
    different years, for Germany and Sudan. No rule on the codes ranks them, so a UN task
    ranks a refusal's close codes by the release list itself (``tasks._un_ranked``). The
    two lists agree on every one of these codes."""
    groups = _shared_groups()
    assert len(groups) == 23
    assert all(shared_three_letter_code(three) for three in groups)
    exports, imports = (_reporters(endpoint) for endpoint in UN_RELEASES)
    members = {code for codes in groups.values() for code in codes}
    assert members & exports == members & imports, "the two lists agree on these codes"
    parent_of = {
        str(r["countryCode"]): str(r["countryParentCode"])
        for r in PackagedList.load(PACKAGE, "countries").records
    }
    reported = {three: [c for c in codes if c in exports] for three, codes in groups.items()}
    for three, parent, child in [
        ("AUS", "AS", "A2"),
        ("NOR", "NO", "N3"),
        ("NZL", "NZ", "N1"),
        ("ISR", "IS", "I2"),
        ("ITA", "IT", "I1"),
        ("ANT", "NT", "N2"),
    ]:
        assert parent_of[child] == parent, three
        assert reported[three] == [parent], f"{three}: the parent reports, never the child"
    for three, parent, child in [("FRA", "FR", "F1"), ("CHE", "SZ", "SR"), ("ETH", "ET", "E1")]:
        assert parent_of[child] == parent, three
        assert reported[three] == [child], f"{three}: the child reports, never the parent"
    for three, parent, child in [("DEU", "GM", "GE"), ("SDN", "SU", "S2")]:
        assert parent_of[child] == parent, three
        assert sorted(reported[three]) == sorted([parent, child]), f"{three}: both report"


@pytest.mark.parametrize(
    ("value", "shared"),
    [
        ("AUS", True),
        ("aus", True),
        (" aus ", True),
        ("FRA", True),
        ("ISL", False),
        ("CHN", False),
        ("AS", False),
        ("ZZZ", False),
        (2, False),
        (None, False),
    ],
)
def test_shared_three_letter_code(value: object, shared: bool) -> None:
    """``AUS`` is the ISO code of ``A2`` and ``AS``, read as core reads a hint; ``ISL`` and ``CHN``
    lead to one code each; a listed code, unknown text or no text is no shared code."""
    assert shared_three_letter_code(value) is shared


def test_reporters_rank_only_the_codes_a_shared_iso_code_leads_to() -> None:
    """Without reporters the current code comes first (``A2``); with the UN Trade release
    list's reporters, the one it holds (``AS``)."""
    reporters = _reporters("get_un_trade_export_data_release_info")
    with pytest.raises(UnknownCode, match=r"Did you mean A2 \(Australia\), AS \(Australia\)\?"):
        validate_country_code("AUS", "reporter_code")
    with pytest.raises(UnknownCode, match=r"Did you mean AS \(Australia\), A2 \(Australia\)\?"):
        validate_country_code("AUS", "reporter_code", reporters=reporters)
    with pytest.raises(UnknownCode, match=r"Did you mean NO \(Norway\), N3 \(Norway\)\?"):
        validate_country_code("NOR", "partner_country_code", reporters=reporters)
    assert validate_country_code("AS", "reporter_code", reporters=reporters) == "AS"


def test_every_un_reporter_and_partner_recorded_passes_without_a_discontinuation_check() -> None:
    """Every reporter of both recorded release lists and every reporter and partner of the
    three recorded answers is a listed code; nine reporters are listed for years after
    their ``discontinuedOn``. Two of them, ``DA`` (Denmark) and ``RB`` (Serbia and
    Kosovo), are leaves, whose months after their last a Census task answers with the
    empty list (``leaf_last_month``); the other seven are parents, which have no last
    month."""
    reporters = {
        str(r["reporterCode"])
        for endpoint in UN_RELEASES
        for r in _fixture_records(endpoint, "all")
    }
    codes = {
        str(r[field])
        for endpoint, case in UN_DATA
        for r in _fixture_records(endpoint, case)
        for field in ("reporterCountryCode", "partnerCountryCode")
    }
    for code in sorted(reporters | codes):
        assert validate_country_code(code, "partner_code", reason=UN_PARTNER_REASON) == code
    assert {"AS", "NO", "DA", "IT", "NZ"} <= reporters | codes
    assert leaf_last_month("DA") == "198712"
    assert leaf_last_month("RB") is not None
    assert leaf_last_month("AS") is None


def test_every_recorded_hs6_code_is_packaged() -> None:
    """The refusal of a six-digit code rests on it: no recorded UN Trade record carries an HS6
    code that GATS's own list lacks."""
    packaged = PackagedList.load(PACKAGE, "HS6Commodities")
    listed = {str(record["hS6Code"]) for record in packaged.records}
    recorded = {
        str(r["hS6Code"]) for endpoint, case in UN_DATA for r in _fixture_records(endpoint, case)
    }
    assert recorded <= listed


@pytest.mark.parametrize(
    ("code", "closest"),
    [
        (
            "020119",
            [
                ("020110", "Bovine Carcass Fr/Ch"),
                ("020120", "Bovine Bone In Fr/Ch"),
                ("020130", "Bovine Boneless Fr/Ch"),
            ],
        ),
        (
            "030400",
            [
                ("030410", "Fish Fillets, ex. Steaks, Fr/Ch"),
                ("030411", "Swordfish Fillets, ex. Steaks, Fr/Ch"),
                ("030412", "Toothfish Fillets, ex Steaks, Fr/Ch"),
            ],
        ),
        (
            "999999",
            [
                ("981700", "Duty Free Nesoi"),
                ("981400", "Tea Duty Free"),
                ("980800", "Imports Us Gov"),
            ],
        ),
    ],
)
def test_a_full_hs6_code_the_list_lacks_names_the_codes_sharing_its_digits(
    code: str, closest: list[tuple[str, str]]
) -> None:
    """``020119`` is not listed: the codes of its heading, 0201, come first, nearest first. The
    UN Trade tasks hand ``closest_hs6_codes`` to the look-up, which asks it for the codes of
    GATS's own list."""
    with pytest.raises(UnknownCode) as info:
        HS6_CODES.check("hs6_code", code, closest=closest_hs6_codes, reason=HS6_REASON)
    error = info.value
    assert status_for(error) == 422
    assert (error.param, error.value, error.list_name, error.fetched) == (
        "hs6_code",
        code,
        "HS6Commodities",
        FETCHED["HS6Commodities"],
    )
    assert list(error.closest) == closest
    first, name = closest[0]
    assert error.message.startswith(
        f"{code!r} is not a hs6_code in the packaged HS6Commodities list (fetched "
        f"2026-10-28). Nothing was sent. Did you mean {first} ({name}), "
    )
    assert f"{HS6_TASK} lists the packaged codes" in error.message
    assert "partner" not in error.message


def test_a_code_of_gats_own_list_that_is_no_number_is_close_to_no_hs6_code() -> None:
    """GATS's own list may hold by now a code that is no six digits: it is passed over, and the
    refusal never fails on it."""
    names = {"020110": "Carcass", "0201AB": "Letters", "": "None", "020120": "Bone in"}
    assert closest_hs6_codes("020119", names) == [("020110", "Carcass"), ("020120", "Bone in")]


@pytest.mark.parametrize(
    "code",
    [
        "",
        "0304441",
        "03.04",
        " 03",
        "03 ",
        "ab",
        "\N{FULLWIDTH DIGIT ZERO}\N{FULLWIDTH DIGIT THREE}",
        "\N{SUPERSCRIPT THREE}",
        3,
        None,
    ],
)
def test_other_hs6_filters_are_refused(code: object) -> None:
    """Seven digits, punctuation, spaces, letters, full-width or superscript digits, a
    number: refused as malformed, before any list is read."""
    with pytest.raises(InvalidRequestError, match="hs6_code must be 1 to 6 digits as text") as info:
        validate_hs6_prefix(code)  # type: ignore[arg-type]
    assert not isinstance(info.value, UnknownCode)
    assert f"{HS6_TASK} lists the codes" in info.value.message


@pytest.mark.parametrize("code", ["030444", "020119", "999999", "99999", "0201", "02", "0"])
def test_the_hs6_prefix_check_is_the_shape_alone(code: str) -> None:
    """``list_hs6_commodities``'s filter: 1 to 6 digits pass, a six-digit code the packaged
    list lacks (``"020119"``) included, since it selects nothing from that list; the UN
    Trade tasks look that code up at GATS."""
    assert validate_hs6_prefix(code) == code


def test_the_year_message_names_both_data_series() -> None:
    with pytest.raises(InvalidRequestError) as info:
        validate_year(19)
    assert info.value.message == (
        "year must be a four-digit year such as 2026, got 19. Nothing was sent. GATS's Census "
        "data starts in January 1967, its UN Trade data in 1989."
    )
    with pytest.raises(InvalidRequestError, match=r"^statistical_year must be a four-digit"):
        validate_year(19, "statistical_year")
    assert validate_year(1987, "statistical_year") == 1987


REFUSED_BEFORE_A_REQUEST: list[tuple[Callable[[], object], str]] = [
    (lambda: params.validate_country_code(2, "partner_code"), "partner_code must be"),  # type: ignore[arg-type]
    (lambda: params.validate_customs_district_id("10"), "customs_district_id must be"),  # type: ignore[arg-type]
    (lambda: params.validate_year(99), "year must be a four-digit year"),
    (lambda: params.validate_month(13), "month must be a whole number"),
    (lambda: params.validate_hs10_code("03.04"), "hs10_code must be 1 to 10 digits"),
    (lambda: params.validate_hs6_prefix("x"), "hs6_code must be 1 to 6 digits"),
]
"""Each refusal of a check that ``params`` makes itself, with the start of its message."""


@pytest.mark.parametrize(("refuse", "opening"), REFUSED_BEFORE_A_REQUEST)
def test_a_refusal_before_a_request_says_that_nothing_was_sent(
    refuse: Callable[[], object], opening: str
) -> None:
    """Every check runs before a task's first request, so its refusal says so after its
    first sentence (conventions §5), as core's ``UnknownCode`` does."""
    with pytest.raises(InvalidRequestError) as info:
        refuse()
    message = info.value.message
    assert message.startswith(opening)
    _, rest = message.split(". ", 1)
    assert rest.startswith("Nothing was sent."), message
    assert message.count("Nothing was sent.") == 1


@pytest.mark.parametrize(
    ("list_name", "code", "name"),
    [
        ("countries", "countryCode", "countryName"),
        ("regions", "regionCode", "regionName"),
        ("HS6Commodities", "hS6Code", "commodityName"),
        ("unitsOfMeasure", "unitOfMeasureId", "unitOfMeasureName"),
        ("customsDistricts", "customsDistrictId", "customsDistrictName"),
    ],
)
def test_each_packaged_list_is_declared_once_for_its_checks_and_names(
    list_name: str, code: str, name: str
) -> None:
    """``params`` declares each packaged list once, ``PackagedList.codes``, which core's
    ``check`` refuses an argument by and ``NamedBy`` names a record's codes by (sdk-core
    ADR-0045)."""
    declared = {
        "countries": params.COUNTRIES,
        "regions": params.REGIONS,
        "HS6Commodities": params.HS6_CODES,
        "unitsOfMeasure": params.UNITS,
        "customsDistricts": params.DISTRICTS,
    }[list_name]
    assert isinstance(declared, PackagedCodes)
    assert (declared.list_name, declared.code) == (list_name, code)
    first = declared.packaged.records[0]
    assert declared.name_of(first[code]) == " ".join(str(first[name]).split())
