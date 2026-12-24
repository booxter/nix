{
  lib,
  claims,
  hostname,
  requiredHosts,
  availabilityGroups,
}:
let
  roles = builtins.attrValues claims;
  operation =
    name:
    let
      restrictions = map (role: role.${name}) roles;
      cadences = map (rule: rule.cadence) restrictions;
      days = lib.unique (lib.filter (day: day != null) (map (rule: rule.weekday) restrictions));
      weekly = builtins.elem "weekly" cadences;
    in
    if builtins.elem "never" cadences then
      null
    else if weekly && builtins.length days > 1 then
      throw "${hostname}.${name} requires incompatible weekdays: ${lib.concatStringsSep ", " days}"
    else
      {
        every = if weekly then { weeks = 1; } else { days = 1; };
        window = if weekly && days != [ ] then "maintenance-${builtins.head days}" else "maintenance";
      };
  upgrade = operation "switch";
  reboot = operation "reboot";
  withUpgrade = reboot != null && reboot == upgrade;

  job =
    timing: actions:
    timing
    // {
      inherit actions;
      durationMinutes = lib.mkDefault 30;
      recoveryMinutes = lib.mkDefault (if builtins.elem "reboot" actions then 5 else 0);
      resources = {
        hosts = lib.genAttrs requiredHosts (_: "shared") // {
          ${hostname} = "exclusive";
        };
        groups = lib.genAttrs availabilityGroups (_: "exclusive");
      };
    };
in
lib.optionalAttrs (upgrade != null) {
  upgrade = job upgrade ([ "upgrade" ] ++ lib.optional withUpgrade "reboot");
}
// lib.optionalAttrs (reboot != null && !withUpgrade) {
  reboot = job reboot [ "reboot" ] // {
    # Include that morning's kernel in the weekly reboot.
    after = lib.optional (upgrade != null && upgrade.every ? days) "upgrade";
  };
}
