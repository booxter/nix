{ pkgs, ... }:
let
  inherit (pkgs) lib;
  authorPython = pkgs.python3.withPackages (ps: [ ps.pillow ]);
  plannerPython = pkgs.python3.withPackages (ps: [
    ps.fastapi
    ps.jsonschema
    ps.openai
    ps.pydantic
    ps.uvicorn
  ]);
  disc =
    pkgs.runCommand "repairr-menu-dvd"
      {
        nativeBuildInputs = [
          authorPython
          pkgs.ffmpeg-full
          pkgs.dvdauthor
        ];
      }
      ''
        python3 ${./repairr-dvd-menu/author.py} "$out" \
          ${pkgs.dejavu_fonts}/share/fonts/truetype/DejaVuSans.ttf \
          ${./repairr-dvd-menu/part-1.png} ${./repairr-dvd-menu/part-2.png}
      '';
  roots."root:downloads" = "/srv/downloads";
  helper = import ../../nixos/_mixins/media-repair/helper.nix { inherit lib pkgs roots; };
  key = pkgs.writeText "repairr-menu-key" "test-key";
  socket = "/run/repairr-planner/planner.sock";
  config = (pkgs.formats.json { }).generate "repairr-menu.json" {
    Roots = roots;
    Helper = helper;
    PlannerSocket = socket;
    Database = "/var/lib/repairr/jobs.db";
    MetricsFile = "/var/lib/repairr/metrics.prom";
    Listen = "127.0.0.1:8790";
    Origins = [ "https://localhost" ];
    Radarr = {
      URL = "http://127.0.0.1:7878";
      APIKeyFile = key;
      DisableFile = "/run/pause-repairs";
    };
    Lidarr = {
      URL = "http://127.0.0.1:7878";
      APIKeyFile = key;
      DisableFile = "/run/pause-lidarr-repairs";
    };
    SABnzbdURL = "http://127.0.0.1:7878";
    TransmissionURL = "http://127.0.0.1:7878/transmission/rpc";
    SABnzbdKeyFile = key;
    Timeouts = {
      RequestSeconds = 30;
      ProbeSeconds = 30;
      MediaSeconds = 120;
      PlanningSeconds = 30;
      ResponseGraceSeconds = 30;
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "repairr-dvd-menu";
  nodes.machine = {
    virtualisation.memorySize = 3072;
    environment.systemPackages = [
      pkgs.curl
      pkgs.jq
      pkgs.ffmpeg-full
      pkgs.python3
    ];
    environment.etc."repairr.json".source = config;
    systemd.services.repairr-fixture = {
      wantedBy = [ "multi-user.target" ];
      preStart = ''
        mkdir -p /srv/downloads/Menu.Movie.2026 /var/lib/repairr
        cp -r --no-preserve=mode ${disc}/. /srv/downloads/Menu.Movie.2026/
        touch /run/pause-repairs
      '';
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python3 ${./repairr-dvd-menu/server.py}";
    };
    systemd.services.repairr-planner = {
      wantedBy = [ "multi-user.target" ];
      environment.PYTHONPATH = "${pkgs.media-repair-planner}/${pkgs.python3.sitePackages}";
      serviceConfig = {
        RuntimeDirectory = "repairr-planner";
        ExecStart = "${pkgs.systemd}/bin/systemd-socket-activate -E PYTHONPATH -l ${socket} ${plannerPython}/bin/python3 ${./repairr-dvd-menu/planner.py} --socket-fd 3 --model fixture/menu --openrouter-provider fixture --openrouter-api-key-file ${key} --output-tokens 1024 --reasoning none --timeout-seconds 30 --planning-timeout-seconds 30";
      };
    };
    systemd.services.repairr = {
      after = [ "repairr-fixture.service" ];
      requires = [ "repairr-fixture.service" ];
      serviceConfig = {
        StateDirectory = "repairr";
        ExecStart = "${lib.getExe pkgs.repairr} --config /etc/repairr.json";
      };
    };
  };
  testScript = builtins.readFile ./repairr-dvd-menu/test.py;
}
