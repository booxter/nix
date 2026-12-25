{ pkgs, scenario }:
let
  inherit (pkgs) lib;
  downloads = "/var/lib/repairr-pipeline";
  release = "${downloads}/Example.Movie.2026";
  video = "${release}/movie.mkv";
  album = "${downloads}/Example.Album";
  fixtureURL = "http://127.0.0.1:7878";
  roots."root:downloads" = downloads;
  helper = import ../../../nixos/_mixins/media-repair/helper.nix {
    inherit lib pkgs roots;
  };
  key = pkgs.writeText "repairr-test-key" "test-key";
  plannerSocket = "/run/repairr-planner/planner.sock";
  config = (pkgs.formats.json { }).generate "repairr-pipeline.json" {
    Roots = roots;
    Helper = helper;
    PlannerSocket = plannerSocket;
    Database = "/var/lib/repairr/jobs.db";
    MetricsFile = "/var/lib/repairr/metrics.prom";
    Listen = "127.0.0.1:8790";
    Origins = [ "https://localhost" ];
    Radarr = {
      URL = fixtureURL;
      APIKeyFile = key;
      DisableFile = "/run/pause-radarr-repairs";
    };
    Lidarr = {
      URL = fixtureURL;
      APIKeyFile = key;
      DisableFile = "/run/pause-lidarr-repairs";
    };
    TransmissionURL = "${fixtureURL}/transmission/rpc";
    SABnzbdURL = fixtureURL;
    SABnzbdKeyFile = key;
    Timeouts = {
      RequestSeconds = 30;
      ProbeSeconds = 30;
      MediaSeconds = 60;
      PlanningSeconds = 30;
      ResponseGraceSeconds = 30;
    };
  };
  node = fixture: {
    systemd.tmpfiles.rules = [ "d ${downloads}/.media-repair 0750 root root -" ];
    environment.systemPackages = [
      pkgs.curl
      pkgs.jq
      pkgs.repairr
    ];
    environment.etc."repairr.json".source = config;
    systemd.services.repairr-fixture = fixture // {
      wantedBy = [ "multi-user.target" ];
    };
    systemd.services.scripted-planner = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        RuntimeDirectory = "repairr-planner";
        ExecStart = "${pkgs.systemd}/bin/systemd-socket-activate -l ${plannerSocket} ${lib.getExe pkgs.python3} ${./planner.py}";
      };
    };
    # The test starts the daemon with repairs paused so it can see the saved
    # decision before allowing the next step to inspect the source again.
    systemd.services.repairr.serviceConfig = {
      StateDirectory = "repairr";
      ExecStart = "${lib.getExe pkgs.repairr} --config /etc/repairr.json";
    };
  };
  movieNode = node (import ./movie-fixture.nix { inherit pkgs video; });
  movieUpgrade = {
    imports = [ movieNode ];
    systemd.services.repairr-fixture = {
      environment.UPGRADE = "1";
      preStart = lib.mkAfter ''
        ${pkgs.ffmpeg-headless}/bin/ffmpeg -v error -y \
          -f lavfi -i color=size=1280x720:rate=1 -f lavfi -i anullsrc \
          -map 0:v -map 1:a -map 1:a -t 1 -c:v mpeg4 -c:a aac \
          -metadata:s:a:0 language=eng -metadata:s:a:1 language=rus ${video}
      '';
    };
  };
  albumNode = {
    imports = [
      (node (
        import ./album-fixture.nix {
          inherit pkgs album;
          singleTrack = scenario == "lidarr-single-track";
          splitImage = builtins.elem scenario [
            "lidarr-cue-tags"
            "lidarr-disguised-iso"
          ];
          isoImage = scenario == "lidarr-disguised-iso";
          multiDisc = scenario == "lidarr-multidisc";
          archived = scenario == "lidarr-import";
          port = 7878;
        }
      ))
    ];
  };
  cueTagsNode = {
    imports = [ albumNode ];
    environment.systemPackages = [ pkgs.ffmpeg-headless ];
  };
  # Only a VM can advance the guest clock to the next retry deadline.
  advancesClock = builtins.elem scenario [
    "lidarr-import"
    "lidarr-removal"
    "radarr-import"
    "radarr-removal"
  ];
  scenarios = {
    radarr-import = movieNode;
    radarr-upgrade = movieUpgrade;
    radarr-changed = movieUpgrade;
    lidarr-upgrade = {
      imports = [ albumNode ];
      systemd.services.repairr-fixture.environment.UPGRADE = "1";
    };
    radarr-workspace-recovery = {
      imports = [ movieNode ];
      systemd.services.repairr-fixture.environment.ARCHIVED_DOWNLOAD = "1";
    };
    radarr-removal = movieNode;
    radarr-missing-movie = movieNode;
    radarr-lost-response = movieNode;
    radarr-interrupted = movieNode;
    radarr-file-choice = {
      imports = [ movieNode ];
      systemd.services.repairr-fixture.preStart = lib.mkAfter ''
        cp ${video} ${release}/theatrical.mkv
      '';
    };
    lidarr-import = albumNode;
    lidarr-removal = albumNode;
    lidarr-rejected-cue = {
      imports = [ albumNode ];
      systemd.services.repairr-fixture.preStart = lib.mkAfter ''
        cp ${./rejected.cue} "${album}/Album.cue"
      '';
    };
    lidarr-lost-response = albumNode;
    lidarr-single-track = albumNode;
    lidarr-multidisc = {
      imports = [ albumNode ];
      environment.systemPackages = [ pkgs.ffmpeg-headless ];
    };
    lidarr-cue-tags = cueTagsNode;
    lidarr-disguised-iso = cueTagsNode;
    lidarr-release-choice = {
      imports = [ albumNode ];
      systemd.services.repairr-fixture.environment.OFFER_REISSUE = "1";
      # Exercise the same HTTPS origin and secure cookie checks as the operator UI.
      services.caddy = {
        enable = true;
        virtualHosts."https://localhost".extraConfig = ''
          tls internal
          reverse_proxy 127.0.0.1:8790
        '';
      };
      environment.systemPackages = [
        pkgs.chromium
        pkgs.chromedriver
        (pkgs.python3.withPackages (ps: [ ps.selenium ]))
      ];
      environment.etc."choose-release.py".source = ./choose-release.py;
    };
    lidarr-recheck = albumNode;
  };
in
pkgs.testers.runNixOSTest {
  name = "repairr-pipeline-${scenario}";
  ${if advancesClock then "nodes" else "containers"}.machine = scenarios.${scenario};
  testScript =
    builtins.readFile ./helpers.py
    + "\n"
    + builtins.readFile (
      if scenario == "lidarr-disguised-iso" then ./lidarr-cue-tags.py else ./. + "/${scenario}.py"
    );
}
