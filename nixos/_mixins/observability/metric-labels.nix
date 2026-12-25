lib: labels:
let
  escape = lib.replaceStrings [ "\\" "\"" "\n" ] [ "\\\\" "\\\"" "\\n" ];
in
lib.concatStringsSep "," (
  lib.mapAttrsToList (label: value: ''${label}="${escape (toString value)}"'') labels
)
