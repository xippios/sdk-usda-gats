"""What the live run sends when no read is answered, held offline.

The docstring of ``tests/test_live.py`` counts what the nightly run sends. Here its tests run
as they run nightly, in file order, once per parameter set and sharing the client's cache,
with every request answered from memory, so nothing reaches the network
(https://github.com/xippios/sdk-usda-gats/pull/90).
"""

import importlib.util
import inspect
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
import respx
from xippios.core import RetryPolicy, UpstreamError

LIVE = Path(__file__).with_name("test_live.py")
ATTEMPTS = RetryPolicy().max_attempts
"""Core's attempts of a read, four, the first included."""

type LiveTest = Callable[..., Awaitable[None]]


def _live() -> ModuleType:
    """``tests/test_live.py``, loaded as a module of its own; loading it sends nothing."""
    spec = importlib.util.spec_from_file_location("live_count", LIVE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _parameter_sets(test: LiveTest) -> list[dict[str, Any]]:
    """The arguments of each run of ``test``, one set per row of its ``parametrize``."""
    sets: list[dict[str, Any]] = [{}]
    for mark in getattr(test, "pytestmark", []):
        if mark.name != "parametrize":
            continue
        names, rows = mark.args[0], mark.args[1]
        if isinstance(names, str):
            names = [name.strip() for name in names.split(",")]
        rows = [row if len(names) > 1 else (row,) for row in rows]
        sets = [{**done, **dict(zip(names, row, strict=True))} for done in sets for row in rows]
    return sets


def _ignore(name: str, value: object) -> None:
    """``record_property`` of a live test: the properties go nowhere here."""


def _live_tests(module: ModuleType) -> list[tuple[str, LiveTest, dict[str, Any]]]:
    """Each test the module defines, in file order, once per parameter set, with its
    arguments; core's comparison of the packaged lists, which its star import puts there, is
    left out, and its fetches are called by ``LIVE_LISTS``."""
    found: list[tuple[str, LiveTest, dict[str, Any]]] = []
    for name, test in vars(module).items():
        if not name.startswith("test_") or getattr(test, "__module__", None) != module.__name__:
            continue
        takes = inspect.signature(test).parameters
        for arguments in _parameter_sets(test):
            if "record_property" in takes:
                arguments = {**arguments, "record_property": _ignore}
            found.append((f"{name}{sorted(arguments.items())!r:.60}", test, arguments))
    return found


@pytest.mark.anyio
async def test_a_run_whose_every_read_fails_sends_four_attempts_per_test(
    respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NOT RECORDED: an empty HTTP 503 for every request, an answer GATS was never recorded
    sending, to count what core's retries send when no read is answered (conventions §10,
    kind 5). The client's cache keeps an answer of HTTP 200 alone, so each test stops at its
    first read, after core's four attempts, with ``UpstreamError``, and each comparison of a
    packaged list likewise: the run sends four attempts per test, the total that the live
    module's docstring states. Core's waits between the attempts are left out, its count of
    them kept."""
    delay = RetryPolicy.delay

    def no_wait(
        self: RetryPolicy, attempt: int, *, retry_after: float | None = None
    ) -> float | None:
        return None if delay(self, attempt, retry_after=retry_after) is None else 0.0

    monkeypatch.setattr(RetryPolicy, "delay", no_wait)
    route = respx_mock.route().mock(return_value=httpx.Response(503))
    live = _live()
    sent: dict[str, int] = {}
    for name, test, arguments in _live_tests(live):
        before = route.call_count
        with pytest.raises(UpstreamError):
            await test(**arguments)
        sent[name] = route.call_count - before
    for name, (_, fetch) in live.LIVE_LISTS.items():
        before = route.call_count
        with pytest.raises(UpstreamError):
            await fetch()
        sent[f"test_packaged_list_is_current[{name}]"] = route.call_count - before
    assert {name: count for name, count in sent.items() if count != ATTEMPTS} == {}
    stated = " ".join((live.__doc__ or "").split())
    assert f"each of the {len(sent)} tests" in stated
    assert f"{route.call_count} in all" in stated
