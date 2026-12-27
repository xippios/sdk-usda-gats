- `get_customs_district_export_series`, `get_customs_district_import_series` and
  `get_customs_district_reexport_series` return one partner's trade by US customs district
  over a range of months, each record with its month and its district, as Python calls, MCP
  tools and HTTP routes. They take the arguments of the Census series and
  `customs_district_id`, send the release list's request and one per month under the same
  ceiling, 60 months and 24 on the MCP server by default, and leave `meta.vintage` empty, as
  the month tasks by district do. (https://github.com/xippios/sdk-usda-gats/issues/39,
  https://github.com/xippios/sdk-usda-gats/issues/100)
