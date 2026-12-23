{ ... }:
{
  system.stateVersion = "25.11";

  imports = [
    ./jellyfin
    ./ssh.nix
    ./storage.nix
  ];

  hardware.cpu.intel.updateMicrocode = true;

  host = {
    disko.layout = "plain";

    hardware.gpu = {
      vendor = "intel";
      renderDevice = "/dev/dri/renderD128";
    };

    network = {
      interfaces = {
        enp6s0.disablePauseFrames = true;
        enp7s0.disablePauseFrames = true;
      };
      primaryInterface = "enp6s0";
    };

    ups = {
      server = {
        description = "APC Back-UPS RS 1500MS2";
        waitForLowBattery = true;
      };
    };

    maintenance.jobs = {
      backup.durationMinutes = 20;
      offload-beast.durationMinutes = 30;
      offload-srvarr.durationMinutes = 90;
    };

    backups = {
      destination.server = "beast";
      server = {
        repositoryRoot = "/volume2/backups/restic-prod/hosts";
        offsite = {
          backend = "s3";
          endpoint = "https://s3.us-east-005.backblazeb2.com";
          bucket = "ihar-restic-prod";
          prefix = "hosts";
          qos = true;
          storageProvider = "b2";
        };
      };
    };

    lolek.enable = true;
    motion-captcha-bot.enable = true;
    watchstate = {
      settings = {
        import.enabled = true;
        export.enabled = true;
        options = {
          DISABLE_MARK_UNPLAYED = true;
          client.http_version = 1.1;
        };
      };
      backupStagingDirectory = "/volume2/backups/staging/watchstate";
    };
  };
}
