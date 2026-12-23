{
  imports = [
    ./builder.nix
    ./builder-observability.nix
    ./maintenance.nix
  ];

  systemd.services.nix-daemon.serviceConfig = {
    MemoryAccounting = true;
    MemoryMax = "90%";
    OOMScoreAdjust = 500;
  };
}
