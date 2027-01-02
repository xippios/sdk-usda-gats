- The Census and UN Trade data tasks and `get_un_release_dates` look a partner, a reporter, a
  customs district or a six-digit HS6 code that the packaged list lacks up in GATS's own list,
  which the process keeps a day, so that a code that GATS added after this version was built is
  admitted and named in `meta.names`, where 0.4.2 refused it. A code that GATS's list lacks too is
  refused with `UnknownCode` as before, now naming the closest codes of GATS's list and the day it
  was read, and the refusal of a period that GATS has not released names the list in which a newer
  code was looked up. Each list is one request more, so one call sends at most 3 requests in the
  Census month tasks, where it sent 2, 4 in the customs-district month tasks and the UN Trade data
  tasks, where it sent 2, 2 in `get_un_release_dates`, where it sent 1, and, where a series sent
  61 and 25 over MCP, 62 and 26 in the Census series and 63 and 27 in the customs-district series.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/123,
  https://github.com/xippios/sdk-usda-gats/issues/41)
