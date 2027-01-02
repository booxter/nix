{ config, ... }:
let
  GiB = 1024 * 1024 * 1024;
in
{
  nix.settings = import ../_mixins/nix/test-builds.nix // {
    min-free = 30 * GiB;
    max-free = 60 * GiB;
  };

  assertions = [
    {
      assertion =
        config.nix.buildMachines == [ ]
        && !config.nix.distributedBuilds
        && !(config.nix.settings ? post-build-hook)
        && !(config.nix.settings ? netrc-file)
        && config.nix.settings.secret-key-files or [ ] == [ ];
      message = "Zoltar builds must stay local and use public substitutes without signing or publishing.";
    }
  ];
}
