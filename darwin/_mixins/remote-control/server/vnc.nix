{
  config,
  lib,
  ...
}:
let
  cfg = config.host.remote-control.server.vnc;
  users = lib.concatStringsSep "," ([ config.host.username ] ++ cfg.additionalUsers);
  kickstart = "/System/Library/CoreServices/RemoteManagement/ARDAgent.app/Contents/Resources/kickstart";
in
{
  config = lib.mkIf (cfg != null) {
    host.remote-control.inventory.vnc = {
      connection = "direct";
      displays = [ ];
    };

    system.activationScripts.postActivation.text = lib.mkAfter ''
      echo "Configuring Apple Remote Management for ${users}."

      # Avoid legacy VNC password authentication. Screen Sharing.app can use the
      # local macOS account through Apple Remote Management instead.
      ${kickstart} -configure -access -off
      ${kickstart} -configure -allowAccessFor -specifiedUsers
      ${kickstart} \
        -activate \
        -configure \
        -users ${lib.escapeShellArg users} \
        -access -on \
        -privs -ControlObserve \
        -restart -agent
    '';
  };
}
