{ lib, ... }:
let
  cadenceType = lib.types.enum [
    "daily"
    "weekly"
    "never"
  ];
  weekdayType = lib.types.enum [
    "Mon"
    "Tue"
    "Wed"
    "Thu"
    "Fri"
    "Sat"
    "Sun"
  ];
  operationClaimType = lib.types.submodule {
    options = {
      cadence = lib.mkOption {
        type = with lib.types; nullOr cadenceType;
        default = null;
        description = "Maximum frequency allowed for this maintenance operation.";
      };
      weekday = lib.mkOption {
        type = with lib.types; nullOr weekdayType;
        default = null;
        description = "Required weekday when this operation has weekly cadence.";
      };
    };
  };
  claimType = lib.types.submodule {
    options = {
      switch = lib.mkOption {
        type = operationClaimType;
        default = { };
      };
      reboot = lib.mkOption {
        type = operationClaimType;
        default = { };
      };
    };
  };
in
{
  options.host.autoUpgrade = {
    source = lib.mkOption {
      type = lib.types.nonEmptyStr;
      default = "github:booxter/nix";
      internal = true;
      description = "Flake reference prepared for unattended upgrades.";
    };
    requiredHosts = lib.mkOption {
      type = with lib.types; listOf nonEmptyStr;
      default = [ ];
      description = "Hosts needed during both switches and reboots.";
    };
    availabilityGroups = lib.mkOption {
      type = with lib.types; listOf nonEmptyStr;
      default = [ ];
      description = "Groups in which only one member can undergo maintenance at a time.";
    };
    claims = lib.mkOption {
      type = lib.types.attrsOf claimType;
      default = { };
      description = "Role and relationship constraints used to plan unattended maintenance.";
    };
  };
}
