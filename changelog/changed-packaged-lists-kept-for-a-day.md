- The client keeps GATS's answer of `api.get_regions`, `api.get_countries`,
  `api.get_hs6_commodities`, `api.get_units_of_measure` and `api.get_customs_districts` for a day,
  where it kept it for 300 seconds, so that the list tasks under `origin="upstream"` read each list
  once a day.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)
