- `list_regions`, `list_countries`, `list_hs6_commodities`, `list_units_of_measure` and
  `list_customs_districts` take `origin`, keyword-only: `"packaged"`, the default, answers from the
  list shipped with this version as before, without a request or a key, and `"upstream"` reads
  GATS's own list in one request, kept for a day, so that a code that GATS added since shows, with
  `meta.retrieved_at` the time of that read. Under `"upstream"` `list_countries` looks a
  `region_code` that the packaged list lacks up in GATS's own regions, so one call sends at most 2
  requests, and a `country_parent_code` in the countries that answer, and a code that GATS's list
  lacks too is refused with `UnknownCode`.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)
