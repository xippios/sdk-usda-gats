- `list_commodities` asks GATS again for an HS10 list that failed its model, where it repeated the
  error for the rest of the day, and keeps a list that the client's cache does not hold, where each
  call fetched it again. The parsed list is kept for a day in core's `ParsedKeep`, so a call after
  the first sends, decodes and parses nothing.
  (sdk-core ADR-0075, https://github.com/xippios/sdk-usda-gats/issues/44)
