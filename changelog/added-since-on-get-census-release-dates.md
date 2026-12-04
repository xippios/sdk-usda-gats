- `get_census_release_dates` takes `since`, the `meta.vintage` of an earlier call, and keeps
  the months released strictly later after the one request:
  `get_census_release_dates("X", since="2026-09-03T08:00:00")` is August 2026 alone as
  recorded. A `since` with a time zone, or one that is no ISO date and time, raises
  `InvalidRequestError` before the request, and the MCP tool's cap note names the filter.
  (sdk-core ADR-0052, https://github.com/xippios/sdk-usda-gats/issues/43)
