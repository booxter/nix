{
  _patched.inventory = builtins.derivation {
    name = "patched-inventory";
    system = "builtin";
    builder = "builtin:fetchurl";
    url = "file://${toString ../inventory.json}";
    outputHash = builtins.hashFile "sha256" ../inventory.json;
    outputHashAlgo = "sha256";
    outputHashMode = "flat";
  };
}
