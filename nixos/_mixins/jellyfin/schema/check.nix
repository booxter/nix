{
  lib,
  callPackage,
  runCommand,
}:
let
  types = import ./types.nix { inherit lib; };
  evaluate =
    settings:
    (lib.evalModules {
      modules = [
        { options.settings = types.settings; }
        { config = { inherit settings; }; }
      ];
    }).config.settings;
  rejected = settings: !(builtins.tryEval (builtins.deepSeq (evaluate settings) true)).success;
in
assert
  (evaluate { system.TrickplayOptions.ProcessThreads = 2; }).system == {
    TrickplayOptions.ProcessThreads = 2;
  };
assert rejected { system.Unknown = true; };
assert rejected { encoding.HardwareAccelerationType = "invalid"; };
assert rejected { system.TrickplayOptions.ProcessThreads = 1.5; };
runCommand "jellyfin-schema-current" { } ''
  diff -u ${./settings.json} ${callPackage ./. { }}
  touch "$out"
''
