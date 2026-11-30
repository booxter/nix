{ pkgs, sourceFormat }:
let
  inherit (pkgs) lib;
  name = "repairr-dvd" + lib.optionalString (sourceFormat == "iso") "-iso";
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
        python3 ${./author.py} "$out" \
          ${pkgs.dejavu_fonts}/share/fonts/truetype/DejaVuSans.ttf \
          ${./part-1.png} ${./part-2.png}
      '';
  images = pkgs.runCommand "repairr-dvd-images" { nativeBuildInputs = [ pkgs.xorriso ]; } ''
    mkdir -p "$out"
    xorriso -as mkisofs -quiet -o "$out/Menu.Movie.iso" ${disc}/movie
    xorriso -as mkisofs -quiet -o "$out/Other.Movie.iso" ${disc}/other
  '';
  download = if sourceFormat == "iso" then images else "${disc}/movie";
  roots."root:downloads" = "/srv/downloads";
  helper = import ../../../nixos/_mixins/media-repair/helper.nix { inherit lib pkgs roots; };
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
  inherit name;
  nodes.machine = {
    virtualisation.memorySize = 3072;
    systemd.tmpfiles.rules = [ "d /srv/downloads/.media-repair 0750 root root -" ];
    environment.systemPackages = [
      pkgs.curl
      pkgs.jq
      pkgs.ffmpeg-full
      pkgs.python3
    ];
    environment.etc."repairr.json".source = config;
    environment.etc."reference-dvd".source = "${disc}/movie";
    systemd.services.repairr-fixture = {
      wantedBy = [ "multi-user.target" ];
      preStart = ''
        mkdir -p /srv/downloads/Menu.Movie.2026 /var/lib/repairr
        cp -r --no-preserve=mode ${download}/. /srv/downloads/Menu.Movie.2026/
        touch /run/pause-repairs
      '';
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python3 ${./server.py}";
    };
    systemd.services.repairr-planner = {
      wantedBy = [ "multi-user.target" ];
      environment.PYTHONPATH = "${pkgs.media-repair-planner}/${pkgs.python3.sitePackages}";
      serviceConfig = {
        RuntimeDirectory = "repairr-planner";
        ExecStart = "${pkgs.systemd}/bin/systemd-socket-activate -E PYTHONPATH -l ${socket} ${plannerPython}/bin/python3 ${./planner.py} --socket-fd 3 --model fixture/menu --openrouter-provider fixture --openrouter-api-key-file ${key} --output-tokens 1024 --reasoning none --timeout-seconds 30 --planning-timeout-seconds 30";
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
  testScript = ''
    source_format = ${builtins.toJSON sourceFormat}
  ''
  + builtins.readFile ./test.py;
}
