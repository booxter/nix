{
  config,
  sshKeys,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  inherit (osConfig.nixpkgs.hostPlatform) isDarwin isLinux;
  enabled = config.host.hm.env.roles.developer;
  sshBackend = import ./backend.nix {
    inherit pkgs;
    backend = osConfig.host.ssh.credentials.backend;
  };
  useOpenSshAgent = !sshBackend.useSecretive;
  deviceService = lib.getExe' pkgs.ssh-device "ssh-device-service";
  deviceSocket = "${config.home.homeDirectory}/.ssh/ssh-device-query.sock";
  privateLogDir = "${config.home.homeDirectory}/Library/Logs/nix-darwin-private";
  agentLogPath = "${privateLogDir}/ssh-agent.log";
  deviceLogPath = "${privateLogDir}/ssh-device.log";
  namedYubikeys = map (key: {
    inherit (key) name publicKey;
    label = "${key.realm}.${key.name} (serial ${key.serial})";
  }) sshKeys.yubikeyIdentities;
  sshAskpass =
    if isDarwin then
      pkgs.callPackage ./pkgs/ssh-askpass-macos {
        namedPublicKeys = namedYubikeys;
        indicator = config.host.hm.authRequest.package;
      }
    else
      pkgs.callPackage ./pkgs/ssh-askpass-linux { };
  preBootEndpoints = lib.filterAttrs (
    _: endpoint: endpoint.hostName != osConfig.networking.hostName
  ) osConfig.host.ssh.preBoot.endpoints;
  preBootSettings = lib.mapAttrs (
    _: endpoint:
    {
      HostName = endpoint.hostName;
      HostKeyAlias = endpoint.hostKeyAlias;
      User = if endpoint.user == null then config.home.username else endpoint.user;
      RequestTTY = if endpoint.requestTTY then "force" else "no";
    }
    // lib.optionalAttrs (endpoint.authentication == "password") {
      # FileVault's pre-boot SSH server requires a local account password
      # before the normal host keys and ticket CA are available.
      PreferredAuthentications = "password";
      PasswordAuthentication = true;
      KbdInteractiveAuthentication = false;
      PubkeyAuthentication = false;
    }
  ) preBootEndpoints;
in
{
  imports = [
    ./credentials.nix
    ./known-hosts.nix
    ./ticket-client.nix
  ];

  config = lib.mkIf enabled {
    home.sessionVariables = {
      SSH_ASKPASS = lib.getExe sshAskpass;
      # Direct signing must also show touch prompts when the agent starts empty.
      # macOS has no DISPLAY, so "prefer" cannot launch the native helper there.
      SSH_ASKPASS_REQUIRE = if sshBackend.useYubikey then "force" else "prefer";
    };

    services.ssh-agent.enable = useOpenSshAgent;
    services.ssh-agent.package = sshBackend.openssh;
    systemd.user.services.ssh-agent.Service = lib.mkIf isLinux {
      Environment = [
        "SSH_ASKPASS=${lib.getExe sshAskpass}"
        "SSH_ASKPASS_REQUIRE=force"
      ];
      # OpenSSH ssh-agent exits with status 2 on SIGTERM in this mode; treat that
      # as a clean stop so short-lived user sessions do not look like failures.
      SuccessExitStatus = 2;
    };

    systemd.user.sockets.ssh-device = lib.mkIf (isLinux && sshBackend.useYubikey) {
      Unit.Description = "SSH YubiKey discovery socket";
      Socket = {
        ListenStream = deviceSocket;
        DirectoryMode = "0700";
        SocketMode = "0600";
        RemoveOnStop = true;
      };
      Install.WantedBy = [ "sockets.target" ];
    };

    systemd.user.services.ssh-device = lib.mkIf (isLinux && sshBackend.useYubikey) {
      Unit = {
        Description = "SSH YubiKey discovery";
        Requires = [ "ssh-device.socket" ];
        After = [ "ssh-device.socket" ];
      };
      Service = {
        ExecStart = deviceService;
        Restart = "on-failure";
      };
      Install.WantedBy = [ "default.target" ];
    };

    launchd.agents.ssh-agent.config = lib.mkIf (isDarwin && useOpenSshAgent) {
      EnvironmentVariables = {
        SSH_ASKPASS = lib.getExe sshAskpass;
        SSH_ASKPASS_REQUIRE = "force";
      };
      ProcessType = lib.mkForce "Interactive";
      LimitLoadToSessionType = "Aqua";
      StandardOutPath = agentLogPath;
      StandardErrorPath = agentLogPath;
    };

    launchd.agents.ssh-device = lib.mkIf (isDarwin && sshBackend.useYubikey) {
      enable = true;
      config = {
        ProgramArguments = [ deviceService ];
        KeepAlive = true;
        StandardOutPath = deviceLogPath;
        StandardErrorPath = deviceLogPath;
        Sockets.discovery = {
          SockPathName = deviceSocket;
          SockPathMode = 384; # 0600
        };
      };
    };

    programs.ssh = {
      enable = true;
      enableDefaultConfig = false;

      package = lib.mkDefault sshBackend.openssh;
      settings = preBootSettings;

      includes = [
        # local config
        "config.backup" # prior to home-manager activation
        "config.local" # whatever I may want to add manually
        "~/.ssh/config.d/*"
      ];

      # some servers have a problem with kitty terminfo, be conservative
      extraConfig = ''
        SetEnv TERM=xterm-256color
        WarnWeakCrypto no
      '';
    };
  };
}
