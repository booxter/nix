pkgs: service: slot:
let
  inherit (slot.start) calendar week;
  weeks = slot.every.weeks or 1;
  checkWeek = pkgs.writeShellScript "maintenance-week" ''
    date=${pkgs.coreutils}/bin/date
    # Count local calendar weeks from Monday 1970-01-05. Convert the date
    # at UTC midnight so DST and ISO week 53 cannot shift the cycle.
    today=$("$date" +%F) || exit 255
    midnight=$("$date" --utc --date="$today" +%s) || exit 255
    (( (midnight / 86400 - 4) / 7 % ${toString weeks} == ${toString week} ))
  '';

  # systemd retains the last trigger across timer restarts even with Persistent=no.
  # A new calendar needs a fresh timer or a later slot can fire during activation.
  suffix = builtins.replaceStrings [ " " ":" ] [ "-" "" ] calendar;
in
{
  services.${service}.serviceConfig = pkgs.lib.optionalAttrs (weeks > 1) {
    ExecCondition = checkWeek;
  };
  timers."${service}-${suffix}" = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = calendar;
      Unit = "${service}.service";
    };
  };
}
