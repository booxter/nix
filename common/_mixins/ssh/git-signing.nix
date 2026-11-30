{
  config,
  fleetInventory,
  lib,
  system,
  ...
}:
let
  devices = lib.filterAttrs (
    _: device: device ? signingPublicKey
  ) fleetInventory.yubikeys.${config.host.realm};
  yubikey = lib.mkOption {
    type = lib.types.submodule {
      options.device = lib.mkOption {
        type = lib.types.enum (builtins.attrNames devices);
        description = "Enrolled signing YubiKey in this host's realm.";
      };
      options.identityFile = lib.mkOption {
        type = lib.types.strMatching "[^/]+";
        description = "Signing key handle filename under the operator's ~/.ssh.";
      };
    };
  };
  secretive = lib.mkOption {
    type = lib.types.submodule {
      options.publicKey = lib.mkOption {
        type = lib.types.nonEmptyStr;
        description = "Public signing key held by Secretive.";
      };
    };
  };
  platform = lib.systems.elaborate system;
in
{
  options.host.git.signing.keys = lib.mkOption {
    type = lib.types.listOf (
      lib.types.attrTag (
        { inherit yubikey; } // lib.optionalAttrs platform.isDarwin { inherit secretive; }
      )
    );
    default = [ ];
    description = "Local Git signing credentials, in order of preference.";
  };

  config.assertions = [
    {
      assertion =
        lib.any (key: key ? yubikey) config.host.git.signing.keys
        -> config.host.ssh.credentials.backend == "yubikey";
      message = "A Git signing YubiKey requires the YubiKey agent.";
    }
  ];
}
