{ lib, ... }:
{
  options.host.hardware.storage = {
    mdraid = {
      enable = lib.mkEnableOption "Linux MD software RAID";

      recoverySpeedLimitMax = lib.mkOption {
        type = lib.types.nullOr lib.types.ints.positive;
        default = null;
        description = "Maximum MD background recovery speed in KiB/s.";
      };
    };

    smart.selfTests.enable = lib.mkEnableOption "scheduled SMART short self-tests";

    hba.enable = lib.mkEnableOption "StorCLI-managed host bus adapter";
  };
}
