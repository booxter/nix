{
  config,
  lib,
  pkgs,
  ...
}:
let
  credentials = config.host.ssh.credentials;
  useSecretive = credentials.backend == "secretive";
  installSecretive =
    useSecretive
    || credentials.secretive.enable
    || lib.any (key: key ? secretive) config.host.git.signing.keys;
in
{
  options.host.ssh.credentials.secretive.enable = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = "Install Secretive to enroll and use Secure Enclave keys.";
  };
  options.host.ssh.credentials.secretive.publicKey = lib.mkOption {
    type = lib.types.nullOr lib.types.nonEmptyStr;
    default = null;
    description = "Public signing key managed by Secretive.";
  };

  config = lib.mkIf installSecretive {
    assertions = [
      {
        assertion = !useSecretive || credentials.secretive.publicKey != null;
        message = "Secretive SSH credentials require host.ssh.credentials.secretive.publicKey.";
      }
    ];

    system.tmpfiles.settings.secretive."/Applications/Secretive.app".d = {
      mode = "0555";
      user = "root";
      group = "wheel";
    };

    # Secretive expects its app in /Applications, not the user's Applications
    # directory, for its SSH agent integration.
    system.activationScripts.applications.text = lib.mkAfter ''
      rsyncFlags=(
        --checksum
        --copy-unsafe-links
        --archive
        --delete
        --chmod=-w
        --no-group
        --no-owner
      )

      ${lib.getExe pkgs.rsync} "''${rsyncFlags[@]}" \
        ${pkgs.secretive}/Applications/Secretive.app/ /Applications/Secretive.app
    '';
  };
}
