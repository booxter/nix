{ lib, ... }:
let
  inherit (lib) mkOption types;
  access = types.enum [
    "shared"
    "exclusive"
  ];
  resources =
    description:
    mkOption {
      inherit description;
      type = types.attrsOf access;
      default = { };
    };
  job = types.submodule (
    { name, ... }: {
      options = {
        actions = mkOption {
          type = types.nonEmptyListOf types.nonEmptyStr;
          default = [ name ];
          description = "Actions performed in order within this job's reservation.";
        };
        window = mkOption {
          type = types.nonEmptyStr;
          description = "Fleet window containing the entire run.";
        };
        every = mkOption {
          type = types.addCheck (types.attrsOf types.ints.positive) (
            value: value == { days = 1; } || (builtins.attrNames value == [ "weeks" ] && value.weeks <= 2)
          );
          default = {
            days = 1;
          };
          description = "Run daily, weekly or every other week.";
        };
        durationMinutes = mkOption {
          type = types.ints.positive;
          description = "Minutes available to execute the job.";
        };
        recoveryMinutes = mkOption {
          type = types.ints.unsigned;
          default = 0;
          description = "Additional minutes to keep resources reserved after execution.";
        };
        resources.hosts = resources "Required hosts. Local access defaults to shared.";
        resources.groups = resources "Named resources shared within the realm.";
        after = mkOption {
          type = types.listOf types.nonEmptyStr;
          default = [ ];
          description = "Predecessors on the same scheduling day, named job or host.job.";
        };
      };
    }
  );
in
{
  options.host.maintenance.jobs = mkOption {
    type = types.attrsOf job;
    default = { };
    description = "Recurring work to place in the fleet maintenance plan.";
  };
}
