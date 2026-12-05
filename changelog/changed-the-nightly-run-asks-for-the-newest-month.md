- A caller sees no change. The nightly live run asks for the newest month of each Census
  flow's release list, where it asked for August 2026, calls both release-date tasks with
  `"M"` too and passes `customs_district_id`, `partner_country_code` and `product_type` once
  each, answered from the client's cache. It sends through the `api/` wrappers the three
  requests that the argument checks rest on, an unknown partner, month 13 and an unknown
  reporter: 26 requests, where it sent 23.
  (https://github.com/xippios/sdk-usda-gats/issues/30)
