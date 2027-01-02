"""Packaged GATS reference lists and the argument checks of the data tasks (conventions §3).

Five of the lists GATS publishes, regions, countries, HS6 commodities, units of measure
and customs districts, ship inside the package under ``reference/``, so that listing them and
checking a code that they hold need no network call. GATS answers an unknown partner code with
an empty list, so a code that GATS does not list is refused with core's ``UnknownCode``
(``errors``). ``scripts/refresh_reference.py`` writes the files through the ``api/`` wrappers with
``PackagedList.write``, never by hand, and regenerates ``UnitOfMeasureId`` in
``enums.py``; ``PackagedList.load(PACKAGE, name)`` reads one, and ``reference/README.md``
carries their provenance. Each file keeps upstream's records verbatim, under upstream's
field names. The HS10 list is not packaged: ``tasks.list_commodities`` fetches it live.

A code that its packaged list lacks may be one that GATS added since, so the data tasks look a
country, a customs district and a six-digit HS6 code up in GATS's own list, by core's
``look_up``, which ``tasks`` awaits, since ``models`` imports this module and every wrapper
``models`` (conventions §5; sdk-core ADR-0074). This module holds what sends nothing. What is no
code of GATS's own whatever its list holds by now, a value of another type and an ISO or GENC
code, is refused without a request: ``validate_country_code``, which checks a country code
against the packaged ``countries``, and ``validate_customs_district_id``, which checks a
district against the packaged ``customsDistricts``, refuse it, and the tasks leave their refusal
of any other code to the look-up. ``list_countries`` does so under ``origin="upstream"``; under
``"packaged"`` it sends nothing and refuses by the packaged lists alone. An ISO or GENC code
several listed codes share, ``shared_three_letter_code``, is named with the reporters of a UN
Trade release list first.
``closest_hs6_codes`` ranks the codes that the refusal of a six-digit HS6 code names.

A Census month after the ``discontinuedOn`` of a code that is no other code's parent is a period
without data, answered with ``leaf_note`` (``leaf_last_month``); a code that GATS added since
has no packaged record, so it has no last month. The UN Trade tasks check membership only:
their data keeps codes the countries list marks discontinued in 1987, such as ``DA`` (Denmark),
for 2019. The other checks need no list: a four-digit year, a month from 1 to 12, an HS10 code
or prefix of 1 to 10 digits, an HS6 code or prefix of 1 to 6 (``validate_hs6_prefix``), for the
Census release lists' filter one year or one month as text
(``validate_statistical_year_month``) and for their ``since`` a time without a zone, the reader
that core's ``newer_than`` is handed (``validate_since``). All of them run before any call, the
look-ups among them.

Refresh policy: ``/refresh-reference-data`` runs as a PR of its own before the release
PR, never inside it (conventions §12), and whenever the nightly comparison with GATS's lists
names a code that a packaged list lacks: until then a newer code costs each process one request
for its list a day, and the ``list_*`` tasks show it under ``origin="upstream"`` alone.
"""

import functools
import re
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any

from xippios.core import InvalidRequestError, PackagedCodes, PackagedList

from xippios.usda.gats._client import SOURCE
from xippios.usda.gats.errors import (
    COUNTRIES_TASK,
    DISTRICT_REASON,
    DISTRICTS_TASK,
    HS6_TASK,
    PARTNER_REASON,
)

__all__ = [
    "COUNTRIES",
    "COUNTRY_CODES",
    "DISTRICTS",
    "HS6_CODES",
    "PACKAGED_LISTS",
    "REGIONS",
    "UNITS",
    "closest_hs6_codes",
    "leaf_last_month",
    "leaf_note",
    "shared_three_letter_code",
    "three_letter_codes",
    "validate_country_code",
    "validate_customs_district_id",
    "validate_hs6_prefix",
    "validate_hs10_code",
    "validate_month",
    "validate_since",
    "validate_statistical_year_month",
    "validate_year",
]

PACKAGE = "xippios.usda.gats"
"""The package whose ``reference/`` holds the lists: ``PackagedList.load(PACKAGE, name)``."""

PACKAGED_LISTS: tuple[str, ...] = (
    "regions",
    "countries",
    "HS6Commodities",
    "unitsOfMeasure",
    "customsDistricts",
)
"""Lists that ship inside the package, named as the upstream path names them, in the
snapshot's order.

Keep in step with ``LISTS`` in ``scripts/refresh_reference.py``, one ``Listed`` per list,
which core's frame checks before a refresh. The HS10 list (``commodities``) is not packaged:
``tasks.list_commodities`` fetches it live.
"""

COUNTRIES: PackagedCodes = PackagedList.load(PACKAGE, "countries").codes(
    "countryCode", "countryName", source=SOURCE
)
"""The packaged countries list, declared once: the check and the look-up of a country code and
the names of every country code an answer carries (sdk-core ADR-0045, ADR-0067, ADR-0074)."""

REGIONS: PackagedCodes = PackagedList.load(PACKAGE, "regions").codes(
    "regionCode", "regionName", source=SOURCE
)
"""The packaged regions list: the check and the look-up of ``region_code`` and the names of the
regions."""

HS6_CODES: PackagedCodes = PackagedList.load(PACKAGE, "HS6Commodities").codes(
    "hS6Code", "commodityName", source=SOURCE
)
"""The packaged HS6 list: the look-up of a full ``hs6_code`` and the names of the HS6 codes."""

UNITS: PackagedCodes = PackagedList.load(PACKAGE, "unitsOfMeasure").codes(
    "unitOfMeasureId", "unitOfMeasureName", source=SOURCE
)
"""The packaged units list, which names the four unit ids of every record that holds them."""

DISTRICTS: PackagedCodes = PackagedList.load(PACKAGE, "customsDistricts").codes(
    "customsDistrictId", "customsDistrictName", source=SOURCE
)
"""The packaged customs districts list: the check and the look-up of ``customs_district_id`` and
its names."""

PARTNER_EXAMPLES = '"CH" (China), "MX" (Mexico)'
"""Two partner codes from the packaged list, for messages that name no close code."""

COUNTRY_CODES = (
    "GATS's country codes are its own, two characters, as GATSData_GetCountries lists them, e.g. "
    f"{PARTNER_EXAMPLES}; {COUNTRIES_TASK} lists the packaged ones and searches them by name, ISO "
    "or GENC code."
)
"""What the refusal of a country code says where no code is close, core's ``otherwise``."""

_HS10 = re.compile(r"[0-9]{1,10}")
_HS6 = re.compile(r"[0-9]{1,6}")
_HS6_FULL = re.compile(r"[0-9]{6}")
_THREE = re.compile(r"[A-Z0-9]{3}")
_YEAR_MONTH = re.compile(r"[1-9][0-9]{3}(?:0[1-9]|1[0-2])?")


@functools.cache
def _countries() -> dict[str, dict[str, Any]]:
    """The packaged ``countries`` records by ``countryCode``, in upstream order."""
    packaged = PackagedList.load(PACKAGE, "countries")
    return {str(record["countryCode"]): record for record in packaged.records}


@functools.cache
def _three_letter_codes() -> dict[str, list[str]]:
    """``{isO3Code or gencCode: [countryCode, ...]}``: current codes first, then upstream order.

    ``isO3Code`` repeats (``"CHE"`` is ``SZ``, discontinued in 198712, and ``SR``, both
    Switzerland), so a three-letter code may lead to several partner codes; one without a
    ``discontinuedOn`` comes first.
    """
    by_code: dict[str, list[str]] = {}
    for code, record in _countries().items():
        for field in ("isO3Code", "gencCode"):
            three = record[field]
            if isinstance(three, str) and _THREE.fullmatch(three):
                listed = by_code.setdefault(three, [])
                if code not in listed:
                    listed.append(code)
    current = {code for code, record in _countries().items() if not record["discontinuedOn"]}
    return {
        three: sorted(codes, key=lambda code: code not in current)
        for three, codes in by_code.items()
    }


@functools.cache
def _parent_codes() -> frozenset[str]:
    """The codes another record names as its ``countryParentCode``: GATS's own grouping.

    21 of the 322 packaged codes, among them ``AS`` (Australia, the parent of ``A2``
    Australia, ``CK``, ``HM``, ``KT`` and ``NF``), ``SZ`` (Switzerland, of ``SR`` and
    ``LS``) and ``Y1`` (Leeward-Windward Islands, of nine islands). A record whose
    ``countryParentCode`` is its own code, as 256 are, is no parent by that alone. 19 of
    the 21 carry a ``discontinuedOn``; ``GM`` (Germany) and ``YM`` (Yemen) do not.
    """
    parents: set[str] = set()
    for code, record in _countries().items():
        parent = record.get("countryParentCode")
        if isinstance(parent, str) and parent and parent != code:
            parents.add(parent)
    return frozenset(parents)


def three_letter_codes(value: object) -> tuple[str, ...]:
    """The country codes that an ISO or GENC code leads to, current codes first.

    300 three-letter codes of the packaged ``countries`` list (``_three_letter_codes``), none of
    them a country code of GATS's own, which has two characters. ``value`` is read as core reads
    a value of its ``hints``, stripped and without case (sdk-core ADR-0045, decision 3).

    Args:
        value: What was given as a country code, e.g. ``"CHN"`` (``("CH",)``), ``"aus"``
            (``("A2", "AS")``), ``"AS"`` (``()``: a listed code), ``2`` (``()``: no text).
    """
    if not isinstance(value, str):
        return ()
    return tuple(_three_letter_codes().get(value.strip().upper(), ()))


def shared_three_letter_code(value: object) -> bool:
    """Whether ``value`` is an ISO or GENC code that several listed country codes share.

    23 three-letter codes of the packaged ``countries`` list lead to two or three country
    codes (``three_letter_codes``): ``"AUS"`` to ``A2`` and ``AS``, both Australia,
    ``"FRA"`` to ``F1`` and ``FR``, both France, ``"DEU"`` to ``GM`` and ``GE``. A refusal
    of such a value names them all, current codes first; which of them a UN Trade answer
    uses only a release list shows (``validate_country_code``'s ``reporters``).

    Args:
        value: What was given as a country code, e.g. ``"AUS"`` (``True``), ``"aus"``
            (``True``), ``"ISL"`` (``False``: only ``IC``), ``"AS"`` (``False``: a listed
            code), ``2`` (``False``: no text).
    """
    return len(three_letter_codes(value)) > 1


def _three_letter_hints(code: str, reporters: Collection[str] | None) -> dict[str, str]:
    """Core's ``hints`` for ``code``: what it says of an ISO or GENC code, else none.

    An agent may pass ``"CHN"`` for ``"CH"``. That is no code of GATS's own whatever its list
    holds by now, so ``UnknownCode`` explains it in place of the closest codes and no list is
    looked in (sdk-core ADR-0045, decision 3; ADR-0074). ``reporters`` reorders the codes: those
    it holds first, the others after, each group in the order it had (``"AUS"`` names ``AS``
    before ``A2`` for a UN Trade release list's reporters, ``A2`` first without them).
    """
    codes = list(three_letter_codes(code))
    if not codes:
        return {}
    if reporters is not None:
        codes.sort(key=lambda listed: listed not in reporters)
    named = ", ".join(f"{listed} ({_countries()[listed]['countryName']})" for listed in codes)
    return {
        code: "It is an ISO or GENC code, and GATS's country codes are its own. Did you mean "
        f"{named}?"
    }


def validate_country_code(
    code: str,
    param: str,
    *,
    reason: str = PARTNER_REASON,
    reporters: Collection[str] | None = None,
) -> str:
    """Check a country code against the packaged ``countries`` list; messages name ``param``.

    The check of every code a task takes from that list, which sends nothing: the Census
    ``partner_code``, the UN Trade ``reporter_code``, the UN Trade ``partner_country_code``
    filter and the ``country_parent_code`` filter of ``list_countries``. That filter's refusal is
    this one where the packaged list answers; the data tasks, and ``list_countries`` under
    ``origin="upstream"``, raise it for a value that is no text or an ISO or GENC code alone, and
    look any other code that the packaged list lacks up in GATS's own list
    (``tasks._check_country``).

    Every listed code passes, the 26 with a ``discontinuedOn`` month included. Only the Census
    tasks read that month too, for the 7 of them that are no other code's parent, and answer a
    month after it with the empty list (``leaf_last_month``); the UN Trade data keeps codes the
    countries list marks discontinued long before (``AS``, Australia, ``"198712"``, reports
    exports to 2016 and imports to 2018) and never their same-name successors (``A2``), and that
    rule would answer nothing for some of those the data uses (``DA``, Denmark, ``"198712"``,
    reports exports and imports to 2017).

    A parent code, one another record names as its ``countryParentCode`` (``list_countries``
    shows it), answers a Census task under its own code, as recorded for 2026-08: ``Y1``
    (Leeward-Windward Islands) answers the exports, holding every HS10 code of ``AC`` (Antigua
    and Barbuda), one of its nine islands, at no lower a value, and the imports, the re-exports
    and the customs-district imports (``Y1_2026_8.json`` of each flow, ``AC_2026_8.json``); no
    recording shows whether its records are the sum of its children's. The two-digit codes of
    region ``R99``, ``01`` (Caribbean,nes) to ``18`` (ASEAN), are nobody's parent and pass as
    well; ``01``, ``05``, ``13``, ``16`` and ``18`` answered the exports of 2026-08 with ``[]``
    as recorded, and an empty answer means no data, as for any listed partner without trade.

    Args:
        code: Two characters, as ``GATSData_GetCountries`` lists them, e.g. ``"CH"``
            (China), ``"IC"`` (Iceland), ``"01"`` (Caribbean,nes), ``"AS"`` (Australia,
            discontinued 198712).
        param: The parameter the code was given as, for the messages, e.g.
            ``"partner_code"``, ``"reporter_code"``, ``"partner_country_code"``,
            ``"country_parent_code"``.
        reason: Why an unknown code is refused, the end of ``UnknownCode``'s message,
            e.g. ``errors.PARTNER_REASON``, ``errors.REPORTER_REASON``,
            ``errors.PARENT_REASON``.
        reporters: The codes a UN Trade release list holds as reporters, e.g.
            ``{"AS", "F1", "IC"}``: among the codes an ISO or GENC code leads to, those
            it holds are named first. ``None`` (the default) keeps the countries list's
            order, a current code before a discontinued one.

    Returns:
        The code, unchanged.

    Raises:
        InvalidRequestError: When the code is not text.
        UnknownCode: When the list lacks the code: for an ISO or GENC code such as ``"CHN"``
            naming its country codes, a reporter of ``reporters`` before another code, then a
            current code before a discontinued one; else naming up to three close codes with
            their upstream names, or two examples and ``list_countries`` when none is close.
    """
    if not isinstance(code, str):
        raise InvalidRequestError(
            f"{param} must be a two-character GATS country code as text, such as "
            f"{PARTNER_EXAMPLES}, got {code!r}. Nothing was sent. {COUNTRIES_TASK} lists them.",
            source=SOURCE,
        )
    return COUNTRIES.check(
        param,
        code,
        hints=_three_letter_hints(code, reporters),
        otherwise=COUNTRY_CODES,
        reason=reason,
    )


def leaf_last_month(partner_code: str) -> str | None:
    """The last month a discontinued leaf holds trade, its ``discontinuedOn``; else ``None``.

    26 codes of the packaged ``countries`` list carry a ``discontinuedOn``, a year and month
    as six digits (``"198712"``). 19 of them are parents, codes another record names as its
    ``countryParentCode`` (``SZ``, Switzerland, the parent of ``SR`` Switzerland and ``LS``
    Liechtenstein). Two were recorded for 2026-08: ``Y1`` (Leeward-Windward Islands,
    discontinued 198801) answers the exports, the imports, the re-exports and the
    customs-district imports under its own code, its exports holding every HS10 code of
    ``AC`` (Antigua and Barbuda), one of its nine islands, at no lower a value; ``AS``
    (Australia, discontinued 198712) answers the 669 exports of ``A2`` (Australia), its
    child of the same name, apart from the code, while ``NF`` (Norfolk Island), ``CK``
    (Cocos (Keeling) Islands) and ``KT`` (Christmas Island), three more children, answer
    ``[]``, so that ``A2`` alone and the sum of the children recorded answer alike, ``HM``
    (Heard Island and McDonald Islands) not recorded. On that evidence the package accepts
    every parent for every month, by decision: the other parents were not recorded, and a
    parent has no last month here. The remaining
    7 of the 26 are leaves, nobody's parent: ``D1`` and ``DA`` (Denmark), ``GC`` and ``GE``
    (the two former Germanys), ``RB`` (Serbia and Kosovo), ``YE`` and ``YS`` (the two former
    Yemens). The package reads a leaf's ``discontinuedOn`` as its last month: a month after
    it holds no trade, ``GC`` answered 2026-08 with ``[]`` as recorded, and the Census tasks
    answer it with the empty list and ``leaf_note``. Months compare as six-digit text, as
    upstream writes them; ``YS`` (Yemen (Aden)) reads ``"199091"``, so every month of 1990
    is at or before it and 1991-01 on is after.

    Args:
        partner_code: A listed code, e.g. ``"D1"`` (``"198712"``), ``"SZ"`` (``None``, a
            parent), ``"CH"`` (``None``, current), or one of GATS's own list that the packaged
            one lacks (``None``: it has no packaged record to read).
    """
    record = _countries().get(partner_code)
    if record is None:
        return None
    ended = record["discontinuedOn"]
    if not ended or partner_code in _parent_codes():
        return None
    return str(ended)


def leaf_note(
    partner_code: str, months: Sequence[tuple[int, int]], *, whole: bool, looked_up: str = ""
) -> str:
    """The note on a leaf's months after its last, in every word of the refusal it replaced.

    A Census task refused a leaf's month after its ``discontinuedOn`` until the
    maintainer's decision of 2026-11-26 made it a period without data: the task answers the
    empty list and requests no data for it, and this note keeps every word of that refusal,
    the code's month in GATS's countries list, its own parent where it has one (``GM``,
    Germany, for ``GC`` and ``GE``; ``YM``, Yemen, for ``YE`` and ``YS``) and the listed
    codes of the same ``countryName``, but for what the task answers.

    Args:
        partner_code: A leaf, e.g. ``"D1"`` (Denmark, 198712).
        months: ``(year, month)`` of the months after its last that the call asked for, in
            order and one run, e.g. ``[(2026, 8)]`` or ``[(1988, 1), (1988, 2)]``.
        whole: Whether they are every month of the call, so that no data was requested; else a
            series that requested its other months and not these.
        looked_up: For ``whole``, what the call says of a look-up before this note, e.g.
            ``"The call looked up customs district 62 in GATS's own list of customsDistricts.
            "`` (``tasks._looked_up``); an empty text where the packaged lists hold every code of
            the call, which then sent nothing.
    """
    record = _countries()[partner_code]
    name = record["countryName"]
    fetched = COUNTRIES.packaged.fetched
    same = [
        f"{code} (discontinued {other['discontinuedOn']})" if other["discontinuedOn"] else code
        for code, other in _countries().items()
        if other["countryName"] == name and code != partner_code
    ]
    instead = (
        f"Listed under the same name: {', '.join(same)}."
        if same
        else f"No other listed code carries the name {name!r}; {COUNTRIES_TASK} searches them."
    )
    # A refreshed list may give a leaf no parent, or one it does not list: name a parent
    # only when it is another listed code, so the note itself never fails.
    countries = _countries()
    parent = record.get("countryParentCode")
    if isinstance(parent, str) and parent != partner_code and parent in countries:
        instead = (
            f"Its parent code {parent} ({countries[parent]['countryName']}) is accepted "
            f"for every month. {instead}"
        )
    named = [f"{year:04d}-{month:02d} ({year:04d}{month:02d})" for year, month in months]
    asked = named[0] if len(named) == 1 else f"{named[0]} to {named[-1]}"
    if whole:
        answer = "answers the empty list" if len(named) == 1 else "answer the empty list"
        answer += f". {looked_up}No data was requested." if looked_up else ". Nothing was sent."
    else:
        answer = (
            "adds no rows and was not requested."
            if len(named) == 1
            else "add no rows and were not requested."
        )
    return (
        f"partner_code {partner_code!r} ({name}) was discontinued in {record['discontinuedOn']} "
        f"(discontinuedOn in GATS's countries list, packaged, fetched {fetched:%Y-%m-%d}) "
        f"and is no other code's parent: it holds no trade after that month, so {asked} "
        f"{answer} {instead}"
    )


def validate_customs_district_id(customs_district_id: int) -> int:
    """Check a customs district id against the packaged ``customsDistricts`` list.

    The customs-district operations take no district: a task keeps the records of one
    after the call, so an id the list lacks would select nothing. The check sends nothing. A
    task raises its refusal of a value that is no integer alone, before any request, and looks
    an id that the packaged list lacks up in GATS's own list (``tasks._look_up_district``).

    Args:
        customs_district_id: An integer, as ``GATSData_GetCustomsDistricts`` lists it,
            e.g. ``10`` (NEW YORK, N.Y.), ``30`` (SEATTLE, WASH.), ``52`` (MIAMI, FLA.),
            ``0`` (Z UNKNOW CDIST CODES).

    Returns:
        The id, unchanged.

    Raises:
        InvalidRequestError: When the id is not an integer (``True`` is not ``1``).
        UnknownCode: When the list lacks the id, naming the three nearest listed ids with
            their upstream names, nearest first and the lower of two equally near (core's
            ``nearest``).
    """
    if isinstance(customs_district_id, bool) or not isinstance(customs_district_id, int):
        raise InvalidRequestError(
            "customs_district_id must be an integer id such as 10 (NEW YORK, N.Y.), got "
            f"{customs_district_id!r}. Nothing was sent. {DISTRICTS_TASK} lists them.",
            source=SOURCE,
        )
    return DISTRICTS.check(
        "customs_district_id",
        customs_district_id,
        reason=DISTRICT_REASON,
    )


def validate_year(year: int, param: str = "year") -> int:
    """Check that a year is a four-digit integer; the message names ``param``.

    The snapshot types the Census ``year`` as ``int32`` and the UN Trade ``year`` as a
    string, and states no range for either, so none is invented beyond four digits. The
    Census release lists start at ``"196701"``
    (``tests/fixtures/get_census_export_data_release_info/all.json``), the UN Trade
    lists at ``"1989"`` (``.../get_un_trade_export_data_release_info/all.json``); a
    task checks the month, or the reporter-year, against its list after this, and a
    release-list filter keeps what the list holds for the year.

    Args:
        year: The calendar or statistical year, e.g. ``2026``, ``1967``, ``2019``.
        param: The parameter the year was given as, for the message, e.g. ``"year"``
            (the default), ``"statistical_year"``.

    Returns:
        The year, unchanged.

    Raises:
        InvalidRequestError: When the year is not an integer from 1000 to 9999 (``True``
            is not ``1``).
    """
    if isinstance(year, bool) or not isinstance(year, int) or not 1000 <= year <= 9999:
        raise InvalidRequestError(
            f"{param} must be a four-digit year such as 2026, got {year!r}. Nothing was sent. "
            "GATS's Census data starts in January 1967, its UN Trade data in 1989.",
            source=SOURCE,
        )
    return year


def validate_statistical_year_month(statistical_year_month: str) -> str:
    """Check a filter of the Census release lists: one year or one month, as text.

    ``get_census_release_dates`` keeps the records whose ``statisticalYearMonth``, six digits
    as upstream writes them (``"202608"``), starts with the filter, so the filter is the
    field's year, four digits from 1000 on, or the field itself, a month from ``01`` to
    ``12`` after the year: one year's months or one month (sdk-core ADR-0061, decision 2).
    Any other prefix would select a part of a year, and the package takes none.

    Args:
        statistical_year_month: E.g. ``"2026"`` (the year's months), ``"202608"`` (August
            2026), ``"1967"`` (the first year of both lists).

    Returns:
        The filter, unchanged.

    Raises:
        InvalidRequestError: When it is not text of four ASCII digits, a year from 1000,
            or of six, a year and a month from 01 to 12.
    """
    if (
        not isinstance(statistical_year_month, str)
        or _YEAR_MONTH.fullmatch(statistical_year_month) is None
    ):
        raise InvalidRequestError(
            'statistical_year_month must be a year as four digits, such as "2026", or a month '
            f'as six, such as "202608", as text, got {statistical_year_month!r}. Nothing was '
            "sent.",
            source=SOURCE,
        )
    return statistical_year_month


SINCE_EXAMPLE = "2026-10-06T08:00:00"
"""``meta.vintage`` of both Census release lists as recorded, the ``since`` a refusal names."""


def validate_since(since: object) -> datetime:
    """Read ``since``, the ``meta.vintage`` text of an earlier call, as the naive time it names.

    The package's own reader of its vintage text, which core's ``newer_than`` is handed,
    since core ships none (sdk-core ADR-0052, decision 1; ADR-0059, decision 4). GATS prints
    its release times without a zone (``releaseTimeStamp``, ``"2026-10-06T08:00:00"``), and
    ``meta.vintage`` keeps that text, so ``datetime.fromisoformat`` reads it back; a date
    alone (``"2026-10-06"``) is its midnight. A time with a zone is refused, never converted,
    since comparing it with GATS's would invent a zone for them (conventions §4; sdk-core
    ADR-0041, decision 2), and so is a text that is no ISO date and time.
    ``get_census_release_dates`` calls it before its request, so its refusal says that
    nothing was sent (conventions §5; sdk-core ADR-0052, decision 5).

    Args:
        since: E.g. ``"2026-10-06T08:00:00"`` (the Census lists' newest release as
            recorded), ``"2026-09-03T08:00:00"``, ``"2026-10-06"``.

    Returns:
        The naive time, e.g. ``datetime(2026, 10, 6, 8, 0)``, which compares with a
        release record's ``release_time_stamp``.

    Raises:
        InvalidRequestError: When ``since`` is not text, is no ISO date and time, or carries
            a time zone (``"Z"``, ``"+00:00"``).
    """
    parsed = None
    if isinstance(since, str):
        try:
            parsed = datetime.fromisoformat(since)
        except ValueError:
            parsed = None
    if parsed is not None and parsed.tzinfo is None:
        return parsed
    if not isinstance(since, str):
        reason = "it is not text"
    elif parsed is None:
        reason = "it is not an ISO date and time"
    else:
        reason = "it carries a time zone, and GATS's release times carry none"
    raise InvalidRequestError(
        "since must be the meta.vintage text of an earlier call, an ISO date and time without "
        f"a time zone such as {SINCE_EXAMPLE!r}; got {since!r}, and {reason}. Nothing was sent.",
        source=SOURCE,
    )


def validate_month(month: int) -> int:
    """Check that a month is an integer from 1 to 12.

    GATS answers month 0 and month 13 with HTTP 404 and an empty body
    (``tests/fixtures/get_census_exports/month_0.json`` and ``month_13.json``,
    recorded for China in 2026); month 0 is no whole-year form. The check refuses them,
    and every other month outside 1 to 12, before any call.

    Args:
        month: The calendar month, e.g. ``8`` (August), ``1`` (January).

    Returns:
        The month, unchanged.

    Raises:
        InvalidRequestError: When the month is not an integer from 1 to 12 (``True`` is
            not ``1``).
    """
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise InvalidRequestError(
            f"month must be a whole number from 1 (January) to 12 (December), got "
            f"{month!r}. Nothing was sent. GATS answers month 0 and month 13 with HTTP 404 and "
            "an empty body; "
            "it has no whole-year form of the Census data: ask month by month.",
            source=SOURCE,
        )
    return month


def validate_hs10_code(hs10_code: str) -> str:
    """Check that an HS10 filter is 1 to 10 ASCII digits as text: a full code or a prefix.

    The Census records carry ``hS10Code`` as ten digits as text (``"0103910000"``); the
    filter keeps the records whose code starts with it, so a shorter one is a prefix,
    e.g. the chapter ``"02"``. Digits only: a dot or a space would match nothing.

    Args:
        hs10_code: E.g. ``"0103910000"`` (one product), ``"0201"`` (an HS heading),
            ``"02"`` (chapter 02).

    Returns:
        The filter, unchanged.

    Raises:
        InvalidRequestError: When it is not text of 1 to 10 digits from 0 to 9.
    """
    if not isinstance(hs10_code, str) or _HS10.fullmatch(hs10_code) is None:
        raise InvalidRequestError(
            "hs10_code must be 1 to 10 digits as text: a full HS10 code such as "
            f'"0103910000" or a prefix such as "02" (chapter 02), got {hs10_code!r}. Nothing '
            "was sent.",
            source=SOURCE,
        )
    return hs10_code


def closest_hs6_codes(value: object, codes: Mapping[Any, str]) -> list[tuple[Any, str]]:
    """Up to three HS6 codes sharing the most leading digits with ``value``, nearest first.

    HS codes nest by their leading digits, chapter, heading and subheading, so a listed
    code of the same heading is closer than one that matches more digits elsewhere:
    ``"020119"`` names ``020110``, ``020120`` and ``020130``, the codes of heading 0201.
    Within the same shared length the numerically nearest come first, the lower on a tie.
    Core's ``look_up`` asks it for the codes of GATS's own list, so that a code that GATS added
    since is among them; one that is no six digits is close to none, so a refusal never fails on
    what GATS lists.

    Args:
        value: The code refused, six digits, e.g. ``"020119"``.
        codes: The codes of the list to their names, e.g. ``{"020110": "Bovine Carcass Fr/Ch"}``.
    """
    text = str(value)
    target = int(text)

    def shared(code: str) -> int:
        return next((i for i, (a, b) in enumerate(zip(text, code, strict=False)) if a != b), 6)

    ranked = sorted(
        (code for code in codes if _HS6_FULL.fullmatch(code)),
        key=lambda code: (-shared(code), abs(int(code) - target), code),
    )
    return [(code, codes[code]) for code in ranked[:3]]


def validate_hs6_prefix(hs6_code: str, *, hint: str = f"{HS6_TASK} lists the codes.") -> str:
    """Check that an HS6 filter is 1 to 6 ASCII digits as text: a full code or a prefix.

    The shape alone, as ``validate_hs10_code`` checks an HS10 filter: the filter of
    ``list_hs6_commodities`` keeps the codes that start with it, so a code or a prefix that the
    list lacks selects nothing, an empty list. The UN Trade tasks run it before any
    request and then look a full code that the packaged list lacks up in GATS's own list
    (``tasks._look_up_hs6``). Digits only: a dot or a space would match nothing.

    Args:
        hs6_code: E.g. ``"100190"`` (Wheat, except Durum, one code), ``"0201"`` (an HS
            heading), ``"02"`` (chapter 02).
        hint: The message's last sentence, where to find the codes: by default
            ``list_hs6_commodities``; that task's own filter names its ``search``
            instead, since pointing an agent to the tool it called would go in a circle.

    Returns:
        The filter, unchanged.

    Raises:
        InvalidRequestError: When it is not text of 1 to 6 digits from 0 to 9.
    """
    if not isinstance(hs6_code, str) or _HS6.fullmatch(hs6_code) is None:
        raise InvalidRequestError(
            "hs6_code must be 1 to 6 digits as text: a full HS6 code such as "
            f'"030444" or a prefix such as "03" (chapter 03), got {hs6_code!r}. Nothing was '
            f"sent. {hint}",
            source=SOURCE,
        )
    return hs6_code
