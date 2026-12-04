- `list_countries` takes `country_parent_code`, named after GATS's `countryParentCode`, which
  keeps a parent and its children from the packaged list: `"AS"` gives AS, A2, CK, HM, KT and
  NF, and a child such as `"A2"` gives none. A code the packaged countries list lacks raises
  `UnknownCode` naming the closest, before anything is read. (sdk-core ADR-0061,
  https://github.com/xippios/sdk-usda-gats/issues/38)
