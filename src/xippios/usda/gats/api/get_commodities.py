"""``GET /api/gats/commodities``: every HS10 commodity code with its units of measure.

Reference: ``docs/upstream/openapi/portal-document.json``, operation
``GATSData_GetCommodities``: no parameters, the response typed only as ``object``.
Upstream: "Returns a set of records with Commodity Information. Commodity record contains
HS10 Code and Census and FAS Unit Of Measure IDS. Please see UnitsOfMeasure end point for
Units of measure description." The record shape is the one recorded on 2026-10-26
(``models.Commodity``): one answer, never paged, 24,936 records and about 7.6 MB of JSON,
the largest answer in the family so far, committed whole as
``tests/fixtures/get_commodities/all.json`` (8,383,278 bytes). Error shapes are
mapped once in ``xippios.usda.gats._client.classify``.

Parsing the 24,936 records into models takes longer than the search after it, so the
wrapper keeps the answer it parsed in core's ``ParsedKeep``, ``COMMODITIES``, for a day
(sdk-core ADR-0075). While the list is kept, a call sends no request, parses nothing and
returns the kept list itself, whose ``retrieved_at`` ``tasks.list_commodities`` reports as
``meta.retrieved_at``: the time the list was read from upstream (conventions §4). The
kept records take about 32 MB (the 24,936 models, measured with ``tracemalloc``), and the
first call once the day has passed drops them and reads the list again.

The client caches the path for the same day (``_client.COMMODITIES_TTL``), the ground on
which the tool of ``tasks.list_commodities`` pages (sdk-core ADR-0061, decision 9), and
stores only an answer that parsed. The kept list does not depend on that entry: a list too
large for the cache, or one that the cache evicted, is kept all the same.
"""

from xippios.core import Answer, ParsedKeep

from xippios.usda.gats._client import COMMODITIES_PATH, COMMODITIES_TTL, client
from xippios.usda.gats.models import Commodity

__all__ = ["COMMODITIES", "get_commodities"]

COMMODITIES = ParsedKeep[list[Commodity]](lifetime=COMMODITIES_TTL, maxsize=1)
"""The HS10 list as it was last read, under ``COMMODITIES_PATH``: the one list there is, for
the day that the cache gives the path, since a shorter lifetime would leave the cache's entry
to be parsed on every call (sdk-core ADR-0075, decision 3)."""


async def get_commodities() -> Answer[list[Commodity]]:
    """Call ``GATSData_GetCommodities``, or answer from the list an earlier call read.

    The list is read and parsed once a day: every call while ``COMMODITIES`` keeps it
    returns the same answer (see the module docstring).

    Returns:
        Core's ``Answer``: as ``payload`` every commodity record, current and historical,
        in upstream order (by code), one ``Commodity`` per record, e.g.
            ``Commodity(hs10_code="0103910000", start_date="198901", end_dtate=None,
            product_type="X", commodity_name="SWINE,<50KG EACH",
            commodity_description="SWINE, LIVE, NESOI, WEIGHING LESS THAN 50 KG EACH  (NO)",
            is_ag_commodity=False, census_uom_id1=78, census_uom_id2=78,
            fas_converted_uom_id=78, fas_non_converted_uom_id=78)``,
        and as ``retrieved_at`` when the list was read from upstream, timezone-aware UTC,
        on the first call and on each that the kept list answers. The list is shared by
        those calls: a caller that changes it copies it first.

    Raises:
        AuthError: api.data.gov refused the key in ``DATA_GOV_API_KEY``.
        RateLimitError: api.data.gov's hourly quota for the key is spent.
        ValidationError: The answer is no JSON, or no list of these records; neither the
            cache nor the wrapper keeps such an answer, so the next call asks again.
    """
    kept = COMMODITIES.get(COMMODITIES_PATH)
    if kept is None:
        kept = await client.get_answer(
            COMMODITIES_PATH, parse=list[Commodity], endpoint="GATSData_GetCommodities"
        )
        COMMODITIES.set(COMMODITIES_PATH, kept)
    return kept
