{
  imports = [
    ./btrfs
    ./mount-guards.nix
    ./resources
    ./volumes
  ];

  _module.args.storageIdentities = import ./identities.nix;
}
