- The refusal of a `region_code` or a `country_parent_code` that the packaged list lacks names
  `origin='upstream'`, by which `list_countries` looks a newer code up, and a list given as
  `region_code`, which kept no country, is refused like any value that is no text. An answer of
  `list_countries` without a record names the region it was asked for in `meta.names`, where it
  named none.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/41)
