{ lib, ... }:
{
  imports = [ ./vnc.nix ];

  options.host.remote-control.server.vnc = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.submodule {
        options.additionalUsers = lib.mkOption {
          type = lib.types.listOf (lib.types.strMatching "[a-zA-Z0-9_][a-zA-Z0-9_-]*");
          default = [ ];
          description = "Local accounts granted Screen Sharing access alongside the primary user.";
        };
      }
    );
    default = null;
  };
}
