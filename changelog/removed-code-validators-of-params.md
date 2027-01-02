- `params.validate_partner_code`, `params.validate_reporter_code`, `params.validate_partner_month`
  and `params.validate_hs6_code`: `params.validate_country_code("CH", "partner_code")` checks a
  partner or a reporter against the packaged list, `params.validate_year` and
  `params.validate_month` a month, and `params.validate_hs6_prefix` the form of an HS6 code, which
  `params.HS6_CODES.check("hs6_code", "020130")` checks against the packaged list. The tasks look
  a code that the packaged list lacks up in GATS's own.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/123)
