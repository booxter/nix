{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  username = osConfig.host.username;
  sshBackend = import ./backend.nix {
    inherit pkgs;
    backend = osConfig.host.ssh.credentials.backend;
  };
  ticketPackage = sshBackend.ssh-ticket;
  issuer = osConfig.host.ssh.tickets.issuer;
  ticketStateDir = "${config.xdg.stateHome}/ssh-ticket";
  ticketKeyPath = "${config.home.homeDirectory}/.ssh/fleet-ticket/id_ed25519";
  caKeyPath = "${config.home.homeDirectory}/.ssh/${issuer.keyName}";
  caSigningArgs = if issuer.useAgent then "--ca-agent" else "--no-ca-agent";
  yubikeyAgent = pkgs.callPackage ./pkgs/yubikey-agent.nix {
    identityFiles = map (
      name: "${config.home.homeDirectory}/.ssh/${name}"
    ) osConfig.host.ssh.credentials.yubikey.identityFiles;
  };
  agentIdentityArgs = lib.optionalString sshBackend.useYubikey " --agent-command ${lib.getExe' yubikeyAgent "yubikey-agent"}";
  ticketTargets = map (
    target: target // { principal = "${username}@${target.name}"; }
  ) osConfig.host.ssh.tickets.targets;
  ticketTargetsFile = pkgs.writeText "ssh-ticket-targets.json" (builtins.toJSON ticketTargets);
  # A forwarded agent authenticates with the originating operator's key. Do not
  # ask the remote workstation's hardware to issue a ticket for that session.
  useLocalCredentials = ''!exec "test -n \"$SSH_CONNECTION\" && test -S \"$SSH_AUTH_SOCK\""'';
  ticketHostBlock =
    target:
    let
      patterns = [
        target.name
        "${target.name}.local"
      ];
    in
    {
      name = "ssh-ticket-host-${target.name}";
      value = lib.hm.dag.entryBefore [ "*" ] {
        header = "Host ${lib.concatStringsSep " " patterns}";
        HostName = target.name;
        HostKeyAlias = target.name;
        User = username;
        ForwardAgent = target.allowAgentForwarding;
        AddKeysToAgent = "no";
        ControlMaster = "no";
        ControlPath = "none";
        PreferredAuthentications = "publickey";
        PasswordAuthentication = false;
        KbdInteractiveAuthentication = false;
        PubkeyAuthentication = true;
      };
    };
  ticketIdentityBlock = target: {
    name = "ssh-ticket-identity-${target.name}";
    value = lib.hm.dag.entryBefore [ "*" ] {
      header = "Match originalhost ${target.name},${target.name}.local ${useLocalCredentials}";
      IdentitiesOnly = true;
      IdentityFile = ticketKeyPath;
      CertificateFile = "${ticketStateDir}/%n-cert.pub";
    };
  };
  ticketEnsureBlock =
    target:
    let
      patterns = [
        target.name
        "${target.name}.local"
      ];
      ensureCommand = "${lib.getExe ticketPackage} ensure --targets-file ${ticketTargetsFile} --quiet --ca-key ${caKeyPath} ${caSigningArgs}${agentIdentityArgs} --cert-alias %n ${target.name}";
    in
    {
      name = "ssh-ticket-ensure-${target.name}";
      value = lib.hm.dag.entryBefore [ "*" ] {
        header = "Match originalhost ${lib.concatStringsSep "," patterns} ${useLocalCredentials} exec \"${ensureCommand}\"";
        IdentitiesOnly = true;
      };
    };
  ticketKnownHostSettings = builtins.listToAttrs (
    builtins.concatMap (target: [
      (ticketHostBlock target)
      (ticketIdentityBlock target)
      (ticketEnsureBlock target)
    ]) ticketTargets
  );
  enabled =
    config.host.hm.env.roles.developer
    && osConfig.host.ssh.tickets.trustedCaPublicKeys != [ ]
    && issuer != null;
in
{
  config = lib.mkIf enabled {
    home.packages = [ ticketPackage ];

    home.sessionVariables = {
      SSHT_TARGETS_FILE = "${ticketTargetsFile}";
      SSHT_CA_KEY = caKeyPath;
      SSHT_CA_AGENT = lib.boolToString issuer.useAgent;
    };

    home.file.".ssh/fleet-user-ca.pub" = lib.mkIf issuer.useAgent {
      text = "${issuer.publicKey}\n";
    };

    programs.ssh.settings = ticketKnownHostSettings;
  };
}
