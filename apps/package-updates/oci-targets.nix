let
  targets = builtins.fromJSON (builtins.readFile ./oci-targets.json);
in
builtins.mapAttrs (_: { path, ... }: import (../.. + "/${path}") // { inherit path; }) targets
