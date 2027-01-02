{
  auto-allocate-uids = true;
  use-cgroups = true;
  extra-experimental-features = [
    "auto-allocate-uids"
    "cgroups"
  ];
  extra-system-features = [
    "devnet"
    "uid-range"
  ];
  extra-sandbox-paths = [ "/dev/net" ];
}
