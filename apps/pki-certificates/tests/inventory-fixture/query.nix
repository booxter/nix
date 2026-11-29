{ repo }:
let
  patched = (import (repo + "/.tack"))._patched.inventory;
in
# Match Tack's locked store paths: evaluation must not build the input itself.
builtins.fromJSON (builtins.readFile (builtins.unsafeDiscardStringContext patched.outPath))
