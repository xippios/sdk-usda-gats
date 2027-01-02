"""Why GATS's codes that GATS does not list are refused (conventions §5, sdk-core ADR-0041).

GATS answers an unknown partner code with HTTP 200 and an empty list
(``tests/fixtures/get_census_exports/unknown_partner.json``, ``ZZ``), the same
answer as a listed partner without trade in that month (``no_data_valid_partner.json``,
``BV``, Bouvet Island): nothing in the answer tells the two apart. The package therefore
refuses a code that GATS does not list with core's ``UnknownCode`` before it asks for the data,
naming the closest known codes, or example codes when none is close. A code that the packaged
list holds passes without a request, and for another the data tasks read GATS's own list
(``tasks``; sdk-core ADR-0074). That covers the Census ``partner_code``, the customs district a
task keeps after the call, the UN Trade ``reporter_code``, which GATS answers with ``[]`` when
unknown (``get_un_trade_exports/unknown_reporter.json``), and the UN Trade filters
``partner_country_code`` and a six-digit ``hs6_code``. The ``region_code`` and the
``country_parent_code`` that ``list_countries`` filters by are checked against the packaged
lists alone while that task answers from the package, sending nothing, and the refusal names
``origin``, by which GATS's own list is read (``NEWER_BY_ORIGIN``); under ``origin="upstream"``
they are looked up as the data tasks' codes are. The reasons below go into ``UnknownCode``'s
message as its ``reason=``, each true of the packaged list and of GATS's own, which the message
names before it. A refusal that points to a list task names its MCP tool too, since an agent calls
the tool (conventions §8): the four names below.
"""

__all__ = [
    "COUNTRIES_TASK",
    "DISTRICTS_TASK",
    "DISTRICT_REASON",
    "HS6_REASON",
    "HS6_TASK",
    "NEWER_BY_ORIGIN",
    "PARENT_REASON",
    "PARTNER_REASON",
    "REGIONS_TASK",
    "REGION_REASON",
    "REPORTER_REASON",
    "UN_PARTNER_REASON",
]

COUNTRIES_TASK = "list_countries (over MCP, the tool usda_gats_list_countries)"
"""The countries list task as a refusal names it, with its MCP tool."""

DISTRICTS_TASK = "list_customs_districts (over MCP, the tool usda_gats_list_customs_districts)"
"""The customs districts list task as a refusal names it, with its MCP tool."""

HS6_TASK = "list_hs6_commodities (over MCP, the tool usda_gats_list_hs6_commodities)"
"""The HS6 list task as a refusal names it, with its MCP tool."""

REGIONS_TASK = "list_regions (over MCP, the tool usda_gats_list_regions)"
"""The regions list task as a refusal names it, with its MCP tool."""

REGION_REASON = (
    "list_countries keeps the countries of region_code, so a region that the list lacks would "
    "keep no country, and the package refuses it."
)
"""Why ``list_countries`` refuses a ``region_code`` that the regions list lacks: the
``regionCode`` of each of the 322 packaged countries is one of the 15 packaged regions, so a
region that the list lacks is one that no country record carries, and the filter would answer an
empty list (https://github.com/xippios/sdk-usda-gats/issues/31)."""

PARENT_REASON = (
    "list_countries keeps the countries whose countryParentCode is country_parent_code, and "
    "every countryParentCode is a code of the countries list, so a code that the list lacks "
    "would keep no country, and the package refuses it."
)
"""Why ``list_countries`` refuses a ``country_parent_code`` that the countries list lacks:
each of the 322 packaged records names a listed code as its ``countryParentCode``, 256 codes
in all, so a code the list lacks is one no record names, and the filter would answer an
empty list (https://github.com/xippios/sdk-usda-gats/issues/38). A listed code that no record
names, a child such as ``A2``, answers the empty list."""

NEWER_BY_ORIGIN = "origin='upstream' looks a newer code up in GATS's own list."
"""The way to a code that GATS added since, which ``list_countries`` names after either reason
when it answers from the package (https://github.com/xippios/sdk-usda-gats/issues/41). A value
that is no text and an ISO or GENC code are refused without it, since no list of GATS's holds
one."""

PARTNER_REASON = (
    "GATS answers an unknown partner code with an empty result, the same as a partner "
    "without trade, so the package refuses it."
)
"""Why an unknown ``partner_code`` of a Census task is refused, the default ``reason`` of
``params.validate_country_code``."""

REPORTER_REASON = (
    "GATS answers an unknown reporter code with an empty result, as it answers a year "
    "without data, so the package refuses it."
)
"""Why an unknown ``reporter_code`` of a UN Trade task is refused: ``unknown_reporter.json``
(``ZZ``, 2019), ``future_year.json`` and ``unreleased_year.json`` under
``tests/fixtures/get_un_trade_exports/`` all answer HTTP 200 with ``[]``."""

UN_PARTNER_REASON = (
    "The UN Trade operations take no partner: the task keeps this partner's records after "
    "the call, so a code that the list lacks would give an empty result, and the package "
    "refuses it."
)
"""Why an unknown ``partner_country_code`` of a UN Trade task is refused: there it is a
filter, named after the records' ``partnerCountryCode`` that it reads."""

DISTRICT_REASON = (
    "The customs-district operations take no district; the task keeps this district's records "
    "after the call, so an id that the list lacks would give an empty result, and the package "
    f"refuses it. {DISTRICTS_TASK} lists the packaged ids."
)
"""Why an unknown ``customs_district_id`` of a customs-district task is refused."""

HS6_REASON = (
    "The UN Trade operations take no product: the task keeps the records whose HS6 code "
    "starts with hs6_code after the call, and every HS6 code of the recorded UN Trade "
    "answers is one of GATS's HS6 list, so a full code that the list lacks would give an "
    f"empty result, and the package refuses it. {HS6_TASK} lists the packaged codes."
)
"""Why a six-digit ``hs6_code`` that GATS's own ``HS6Commodities`` list lacks is refused."""
