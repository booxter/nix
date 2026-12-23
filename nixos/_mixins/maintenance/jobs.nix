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
        cadence = mkOption {
          type = types.enum [
            "daily"
            "weekly"
          ];
          default = "daily";
        };
        durationMinutes = mkOption {
          type = types.ints.positive;
          description = "Minutes reserved for the entire job, including recovery.";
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
