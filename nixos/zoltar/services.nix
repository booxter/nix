{
  config,
  lib,
  pkgs,
  ...
}:
let
  home = config.users.users.zoltar.home;
  port = config.host.zoltar.mcpPort;
  tunnelUid = config.users.users.zoltar-tunnel.uid;
  service = {
    wantedBy = [ "multi-user.target" ];
    after = [ "home-manager-zoltar.service" ];
    environment = {
      HOME = home;
      PATH = lib.mkForce "/etc/profiles/per-user/zoltar/bin:/run/current-system/sw/bin";
    };
    serviceConfig = {
      User = "zoltar";
      WorkingDirectory = home;
      UMask = "0077";
      Restart = "on-failure";
      RestartSec = 3;
      NoNewPrivileges = true;
      TasksMax = 1024;
      MemoryMax = "4G";
    };
  };
in
{
  options.host.zoltar.mcpPort = lib.mkOption {
    type = lib.types.port;
    default = 8000;
  };

  config = {
    environment.systemPackages = [ pkgs.pueue ];
    environment.etc."zoltar-pueue.yml".source = (pkgs.formats.yaml { }).generate "pueue.yml" {
      shared = {
        pueue_directory = "/var/lib/zoltar-jobs";
        runtime_directory = "/run/zoltar-jobs";
        unix_socket_path = "/run/zoltar-jobs/control.sock";
      };
    };

    systemd.tmpfiles.rules = [ "d /var/lib/zoltar-jobs/task_logs 0700 zoltar zoltar -" ];
    systemd.services.zoltar-jobs = lib.recursiveUpdate service {
      unitConfig.RequiresMountsFor = "/var/lib/zoltar-jobs/task_logs";
      serviceConfig = {
        ExecStart = "${pkgs.pueue}/bin/pueued -c /etc/zoltar-pueue.yml";
        StateDirectory = "zoltar-jobs";
        StateDirectoryMode = "0700";
        RuntimeDirectory = "zoltar-jobs";
        RuntimeDirectoryMode = "0700";
      };
    };
    systemd.services.zoltar-mcp = lib.recursiveUpdate service {
      wants = [ "zoltar-jobs.service" ];
      after = service.after ++ [
        "zoltar-jobs.service"
        "nftables.service"
      ];
      requires = [ "nftables.service" ];
      serviceConfig.ExecStart = "${lib.getExe pkgs.zoltar-mcp} --http-port ${toString port}";
    };

    networking.nftables = {
      enable = true;
      tables.zoltar = {
        family = "ip";
        content = ''
          chain output {
            type filter hook output priority filter; policy accept;
            ip daddr 127.0.0.1 tcp dport ${toString port} meta skuid != { 0, ${toString tunnelUid} } reject
          }
        '';
      };
    };
  };
}
