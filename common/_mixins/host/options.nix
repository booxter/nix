{ lib, ... }:
{
  options.host = {
    realm = lib.mkOption {
      type = lib.types.nonEmptyStr;
      default = "home";
      description = "Infrastructure and trust realm containing this host.";
    };

    trusted = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Whether this host may use realm caches and receive forwarded SSH agents and SOPS key services.";
    };

    management.manageNetworkIdentity = lib.mkOption {
      type = lib.types.bool;
      description = "Whether this host manages its network identity.";
    };

    username = lib.mkOption {
      type = lib.types.str;
      default = "ihrachyshka";
      readOnly = true;
      internal = true;
      description = "Primary user for managed hosts.";
    };
  };
}
