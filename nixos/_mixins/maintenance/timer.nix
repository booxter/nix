service: start:
let
  # systemd retains the last trigger across timer restarts even with Persistent=no.
  # A new calendar needs a fresh timer or a later slot can fire during activation.
  suffix = builtins.replaceStrings [ " " ":" ] [ "-" "" ] start;
in
{
  "${service}-${suffix}" = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = start;
      Unit = "${service}.service";
    };
  };
}
