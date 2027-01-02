- The package depends on `xippios-core~=0.5.6`, its extras likewise, where 0.4.2 of the package
  took `~=0.5.0`, is updated to sdk-template v0.5.1, from v0.5.0, and applies conventions 1.35.
  It calls `PackagedCodes.look_up`, `UnknownCode.from_live_list` and `ParsedKeep` of core, which
  stand from 0.5.6 on, so an install that has an older core moves to 0.5.6 or later with this
  version.
  (https://github.com/xippios/sdk-template/releases/tag/v0.5.1,
  https://github.com/xippios/sdk-usda-gats/issues/119)
