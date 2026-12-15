{ lib, runCommand }:
let
  schema = import ../../lib/settings-schema.nix {
    inherit lib;
    description = "Test setting.";
  };
  accepts = node: (schema.convert node).check;
  ratio = accepts {
    type = "number";
    minimum = 0;
    maximum = 1;
  };
  count = accepts {
    type = "integer";
    minimum = 1;
  };
  separator = accepts {
    type = "string";
    maxLength = 2;
  };
  schedule = accepts {
    anyOf = [
      { enum = [ false ]; }
      { type = "string"; }
    ];
  };
  percent = accepts {
    type = [
      "number"
      "null"
    ];
    minimum = 0;
    maximum = 100;
  };
in
assert ratio 0 && ratio 0.5 && ratio 1;
assert !(ratio (-0.1)) && !(ratio 1.1);
assert count 1 && !(count 0) && !(count 1.5);
assert separator "" && separator "--" && !(separator "---");
assert schedule false && schedule "15 4 * * *" && !(schedule true);
assert percent null && percent 99.5 && !(percent 101) && !(percent "1");
runCommand "settings-schema" { } ''touch "$out"''
