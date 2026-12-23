{
  fleetInventory,
  maintenancePlanner,
  outputs,
  pkgs,
}:
let
  fleet = import ../lib/maintenance/collect.nix {
    inherit fleetInventory;
    inherit (pkgs) lib;
    inherit (outputs) nixosConfigurations;
  };
  input = (pkgs.formats.json { }).generate "maintenance-jobs.json" fleet;
  app = name: description: {
    inherit description;
    package = pkgs.writeShellScriptBin name ''
      exec ${maintenancePlanner}/bin/${name} ${input} "$@"
    '';
  };
in
{
  maint-show = app "maint-show" "Compare committed and calculated maintenance schedules.";
  maint-update = app "maint-update" "Regenerate maintenance schedules in the checkout.";
}
