- `get_census_release_dates` sets `meta.vintage` to the newest release time of the whole list
  as GATS prints it, `"2026-10-06T08:00:00"` for both lists as recorded, and
  `meta.published_at` to that time, naive and flagged, filtered or not, where both stayed
  empty. A caller passes it as `since` on the next call, while `get_un_release_dates` keeps
  both empty, its feed being frozen. (https://github.com/xippios/sdk-usda-gats/issues/43)
