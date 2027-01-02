- `list_commodities` refuses a `product_type` that no record carries with `UnknownCode`, a subclass
  of the `InvalidRequestError` that it raised. The message names the day on which the list was read
  and the closest types beside those that the records carry, and it says `Nothing was sent.` where
  the list was kept from an earlier call. Over HTTP the status stays 422, and the problem's `type`
  and `title` name `UnknownCode`.
  (sdk-core ADR-0074, https://github.com/xippios/sdk-usda-gats/issues/44)
