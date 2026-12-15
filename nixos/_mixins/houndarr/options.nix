{
  config,
  lib,
  pkgs,
  ...
}:
let
  schema = builtins.fromJSON (builtins.readFile ./schema.json);
  converter = import ../../../lib/settings-schema.nix {
    inherit lib;
    description = "Houndarr search setting.";
  };
  instanceType = lib.types.submodule (
    { name, ... }:
    {
      options = {
        api = lib.mkOption {
          type = lib.types.nonEmptyStr;
          default = name;
          description = "Registered host.web.api consumed by this Houndarr instance.";
        };
        displayName = lib.mkOption {
          type = lib.types.nonEmptyStr;
          default = lib.strings.toSentenceCase name;
        };
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
        };
        settings = lib.mkOption {
          type = converter.convert schema;
          default = { };
          apply = converter.pruneNulls;
          description = "Search settings to manage. Omitted settings remain under Houndarr's control.";
        };
      };
    }
  );
in
{
  options.host.houndarr = {
    enable = lib.mkEnableOption "Houndarr polite search scheduler";

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.houndarr;
    };

    toolsPackage = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ./tools {
        houndarr = config.host.houndarr.package;
      };
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8877;
    };

    stateDir = lib.mkOption {
      type = lib.types.strMatching "^/.*";
      default = "/var/lib/houndarr";
    };

    instances = lib.mkOption {
      type = lib.types.attrsOf instanceType;
      default = { };
    };

    authProxy = {
      userHeader = lib.mkOption {
        type = lib.types.nonEmptyStr;
        default = "X-User";
      };
    };

    backups.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
    };

    observability = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
      };
      interval = lib.mkOption {
        type = lib.types.str;
        default = "2m";
      };
    };

    user = lib.mkOption {
      type = lib.types.nonEmptyStr;
      default = "houndarr";
      internal = true;
    };
    group = lib.mkOption {
      type = lib.types.nonEmptyStr;
      default = "houndarr";
      internal = true;
    };
  };
}
