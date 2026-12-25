{ config, ... }:
{
  # Shutdown, mounting /volume2 and NFS client recovery have taken almost nine minutes.
  host.maintenance.jobs.reboot.recoveryMinutes = 10;

  # Torrent writes can occupy several NFS workers waiting on the same inode.
  services.nfs.server.nproc = 16;

  # Leave bandwidth for NFS while scrubbing roughly 200 TiB each month.
  host.storage.btrfs.scrubLimitMiBPerSec."/volume2" = 128;

  services.snapper.snapshotInterval = "daily";
  host.storage.btrfs.snapshots."/volume2".retention = {
    daily = 4;
    weekly = 3;
    monthly = 2;
    yearly = 0;
  };

  host.storage.volumes.bulk = {
    # Keep /volume2 as the durable path published to existing NFS clients.
    mountPoint = "/volume2";
    device = "/dev/disk/by-uuid/6c1ea7bf-4fd8-482a-aa6e-a35129c628e6";
    fsType = "btrfs";
    mountOptions = [
      "compress=zstd"
      "noatime"
      # Keep SSH available when an interrupted reshape needs operator recovery.
      "nofail"
    ];
    slowActivation = true;
    snapshots = true;
  };

  host.storage.volumes.torrents = {
    mountPoint = "/volume2/Media/torrents";
    device = config.host.storage.volumes.bulk.device;
    fsType = "btrfs";
    # Migration must create this subvolume before activation. Keep it outside
    # parent snapshots, but on the same filesystem so library copies can reflink.
    # NFS also needs this server-side mount boundary to select the child fsid.
    # An export alone leaves colliding subvolume inode numbers under one client
    # device number, making different files appear identical to copy utilities.
    mountOptions = config.host.storage.volumes.bulk.mountOptions ++ [ "subvol=base/Media/torrents" ];
    slowActivation = true;
  };

  host.storage.resources = {
    attic = {
      volume = "bulk";
      relativePath = "attic";
      directoryDefaults = {
        owner = "atticd";
        group = "atticd";
        mode = "0700";
      };
      directories."." = { };
    };
    media = {
      volume = "bulk";
      relativePath = "Media";
      directoryDefaults = {
        group = "media";
        mode = "2775";
      };
      directories = {
        library = { };
        "library/audiobooks" = { };
        "library/books" = { };
        podcasts = { };
      };
      nfs = {
        fsid = 10;
      };
    };
    torrents = {
      volume = "torrents";
      relativePath = ".";
      directoryDefaults.group = "media";
      nfs.fsid = 11;
    };
    paperless = {
      volume = "bulk";
      relativePath = "paperless";
      directoryDefaults = {
        owner = "paperless";
        group = "paperless";
        mode = "0750";
      };
      nfs = {
        fsid = 12;
        anonymousIdentity = "paperless";
      };
    };
  };

  host.hardware.storage = {
    mdraid = {
      enable = true;
      # Keep reshape and recovery I/O gentle enough for media serving.
      recoverySpeedLimitMax = 20000;
    };

    smart = {
      enable = true;
      selfTests.enable = true;
    };

    hba.enable = true;

    diskBays = {
      rows = 5;
      columns = 3;
      mapping = [
        {
          bay = 1;
          row = 1;
          column = 1;
          serial = "ZYD01W48";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 2;
          row = 2;
          column = 1;
          serial = "ZXA0HG90";
          model = "ST24000NM000C-3WD103";
        }
        {
          bay = 3;
          row = 3;
          column = 1;
          serial = "ZYD0CASB";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 5;
          row = 5;
          column = 1;
          serial = "ZYD05Z4J";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 6;
          row = 1;
          column = 2;
          serial = "ZYD041CP";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 7;
          row = 2;
          column = 2;
          serial = "ZXA0RKFF";
          model = "ST24000NM000C-3WD103";
        }
        {
          bay = 9;
          row = 4;
          column = 2;
          serial = "ZXA0B5K4";
          model = "ST24000NM000C-3WD103";
        }
        {
          bay = 10;
          row = 5;
          column = 2;
          serial = "ZXA0FFNN";
          model = "ST24000NM000C-3WD103";
        }
        {
          bay = 11;
          row = 1;
          column = 3;
          serial = "ZYD01W92";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 12;
          row = 2;
          column = 3;
          serial = "ZXA0GW38";
          model = "ST24000NM000C-3WD103";
        }
        {
          bay = 13;
          row = 3;
          column = 3;
          serial = "ZYD02EQQ";
          model = "ST24000NM000H-3KS103";
        }
        {
          bay = 15;
          row = 5;
          column = 3;
          serial = "ZXA0ENE4";
          model = "ST24000NM000C-3WD103";
        }
      ];
    };
  };
}
