"""Record what a parent, two children of Australia and three region codes answer in August 2026.

The Census tasks accept each parent code for every month, and the two parents recorded,
``Y1`` (Leeward-Windward Islands) and ``AS`` (Australia), answered the exports alone
(https://github.com/xippios/sdk-usda-gats/issues/25). One run records eight exchanges,
``RECORDINGS``, each one request of one wrapper: ``Y1`` through the imports, the re-exports
and the customs-district imports; ``CK`` (Cocos (Keeling) Islands) and ``KT`` (Christmas
Island), children of ``AS``, through the exports, to tell whether ``AS``, which answered the
records of ``A2`` (Australia), answers that child alone or the sum of its children; and the
region codes ``05`` (Latin American Integration Association), ``13`` (US Miscellaneous
Pacific Islands) and ``16`` (Southern African Customs Union) through the exports. Every code
passes ``params.validate_country_code``, the check against the packaged list alone, and the
year and the month their checks, which the run calls before any request: it looks no code up
at GATS.

That is ``LIMIT``, 8 requests with the key in ``DATA_GOV_API_KEY``, which the client reads
when it sends and the run never reads. Each goes through this package's client, with its key,
its pace of one request a second and the gateway's quota policy, and is recorded by core's
``record``: sent once, never retried, never answered from the cache nor stored in it, and
written scrubbed of the key (sdk-core ADR-0066, decisions 3 and 8). So a run makes at most 8
attempts. Each exchange is written at ``tests/fixtures/<wrapper>/<code>_2026_8.json``, the
wrapper's directory (conventions §10), its body cut to whole records past ``MAX_BYTES`` and
marked ``truncated`` with the whole answer's count, so that a file stays under the cap of
256 KiB.

An empty answer, ``[]``, is a result: it is recorded and stated, and the run goes on. A
refusal, any status but 200, is recorded as it came and stated, and the run stops. A redirect
is refused by ``record`` before anything is written, and the run stops naming it; so does a
request that fails in transit and the limit. The run is not sent again: it refuses to start
where one of its eight files stands already, and sends nothing then. Run from the repository
root, with the key in the environment::

    uv run python scripts/record_partner_codes.py
"""

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from xippios.core import XippiosError
from xippios.core.testing import Fixture, fixture_path, record

from xippios.usda.gats._client import client
from xippios.usda.gats.params import (
    COUNTRIES,
    validate_country_code,
    validate_month,
    validate_year,
)

YEAR = 2026
"""The year every recording asks for."""

MONTH = 8
"""The month every recording asks for, August, released on 2026-10-06."""


@dataclasses.dataclass(frozen=True)
class Recording:
    """One exchange a run records.

    Attributes:
        wrapper: The wrapper whose request it is, the fixture's directory, e.g.
            ``"get_census_import"``.
        path: The wrapper's path, its partner code, year and month left to fill, as the
            wrapper builds it.
        code: The partner code asked for, e.g. ``"Y1"``.
        what: What it is recorded for.
    """

    wrapper: str
    path: str
    code: str
    what: str

    @property
    def case(self) -> str:
        """The fixture's case, the code, the year and the month, e.g. ``"Y1_2026_8"``."""
        return f"{self.code}_{YEAR}_{MONTH}"

    @property
    def request_path(self) -> str:
        """The path the request is sent to."""
        return self.path.format(code=self.code, year=YEAR, month=MONTH)


EXPORTS = "/api/gats/censusExports/partnerCode/{code}/year/{year}/month/{month}"
"""The path of ``GATSData_GetCensusExports``, as ``api.get_census_exports`` builds it."""

IMPORTS = "/api/gats/censusImports/partnerCode/{code}/year/{year}/month/{month}"
"""The path of ``GATSData_GetCensusImport``, as ``api.get_census_import`` builds it."""

RE_EXPORTS = "/api/gats/censusReExports/partnerCode/{code}/year/{year}/month/{month}"
"""The path of ``GATSData_GetCensusReExports``, as ``api.get_census_re_exports`` builds it."""

DISTRICT_IMPORTS = "/api/gats/customsDistrictImports/partnerCode/{code}/year/{year}/month/{month}"
"""The path of ``GATSData_GetCustomsDistrictsImports``, as
``api.get_customs_districts_imports`` builds it."""

RECORDINGS = (
    Recording("get_census_import", IMPORTS, "Y1", "a parent's imports"),
    Recording("get_census_re_exports", RE_EXPORTS, "Y1", "a parent's re-exports"),
    Recording(
        "get_customs_districts_imports", DISTRICT_IMPORTS, "Y1", "a parent's imports by district"
    ),
    Recording("get_census_exports", EXPORTS, "CK", "a child of AS beside A2"),
    Recording("get_census_exports", EXPORTS, "KT", "a child of AS beside A2"),
    Recording("get_census_exports", EXPORTS, "05", "a region code's exports"),
    Recording("get_census_exports", EXPORTS, "13", "a region code's exports"),
    Recording("get_census_exports", EXPORTS, "16", "a region code's exports"),
)
"""Every exchange a run records, each once, in this order."""

LIMIT = 8
"""The most requests a run sends, one for each of ``RECORDINGS``."""

MAX_BYTES = 80_000
"""The most bytes of a body a fixture keeps, as whole records; the recorder's bound for a
file under the cap of 256 KiB (conventions §10)."""

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
"""Where the fixtures are written, under each wrapper's directory."""


class Stop(Exception):
    """The run ends here: its limit, or a refusal recorded as it came."""


def say(line: str) -> None:
    """Print the line at once, so that a run that stops leaves what it recorded."""
    print(line, flush=True)  # noqa: T201


def answered(fixture: Fixture) -> str:
    """What a recorded answer holds, in words: its records, an empty list, or its status."""
    response = fixture.response
    if response.status != 200:
        return f"HTTP {response.status}, {len(response.content)} bytes"
    if response.truncated:
        kept = len(json.loads(response.body))
        return (
            f"HTTP 200 with {response.original_count} records, cut to the first {kept}, "
            f"{response.original_bytes} bytes whole"
        )
    try:
        records = json.loads(response.body)
    except ValueError:
        return f"HTTP 200, no JSON, {len(response.content)} bytes"
    if records == []:
        return "HTTP 200 with [], empty"
    return f"HTTP 200 with {len(records)} records" if isinstance(records, list) else "HTTP 200"


class Run:
    """One networked run: where it writes, and the requests it has sent.

    Attributes:
        fixtures: The directory the fixtures are written under.
        sent: The requests sent so far.
    """

    def __init__(self, fixtures: Path) -> None:
        self.fixtures = fixtures
        self.sent = 0

    def path_of(self, recording: Recording) -> Path:
        """Where the recording's fixture is written."""
        return fixture_path(self.fixtures, recording.wrapper, recording.case)

    def take(self, recording: Recording) -> None:
        """Record the exchange once and state what it holds.

        The limit is checked before the request.

        Raises:
            Stop: The limit is reached, or the answer is a refusal, recorded as it came.
        """
        if self.sent >= LIMIT:
            raise Stop(f"the limit of {LIMIT} requests, {self.sent} sent")
        self.sent += 1
        written = self.path_of(recording)
        fixture = record(client, recording.request_path, written, max_bytes=MAX_BYTES)
        name = f"{recording.code} {recording.wrapper}"
        say(f"{name}: {answered(fixture)}, written to {written.relative_to(self.fixtures)}")
        if fixture.response.status != 200:
            raise Stop(f"{name} was refused with HTTP {fixture.response.status}, recorded")


def main(argv: Sequence[str] | None = None) -> int:
    """Record every exchange once; a line each."""
    parser = argparse.ArgumentParser(description="Record what eight partner codes answer.")
    parser.add_argument(
        "--fixtures", type=Path, default=FIXTURES, help="the directory of the fixtures"
    )
    args = parser.parse_args(argv)
    validate_year(YEAR)
    validate_month(MONTH)
    for recording in RECORDINGS:
        validate_country_code(recording.code, "partner_code")
    run = Run(args.fixtures)
    standing = [path for path in map(run.path_of, RECORDINGS) if path.exists()]
    if standing:
        named = ", ".join(str(path.relative_to(args.fixtures)) for path in standing)
        raise SystemExit(f"recorded already: {named}; nothing was sent")
    say(
        f"sending at most {LIMIT} requests with the key to {client.config.base_url} through "
        f"xippios-usda-gats's client, each once: {LIMIT} attempts at most"
    )
    try:
        for recording in RECORDINGS:
            say(f"{recording.code} ({COUNTRIES.name_of(recording.code)}): {recording.what}")
            run.take(recording)
    except (Stop, XippiosError, ValueError) as error:
        say(f"stopped with {run.sent} of {LIMIT} requests sent: {error}")
        return 1
    say(f"sent {run.sent} requests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
