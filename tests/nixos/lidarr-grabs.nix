{ pkgs, ... }:
let
  probe = pkgs.buildDotnetModule {
    pname = "lidarr-grabs";
    version = "1";
    src = ./lidarr-grabs;
    projectFile = "Probe.csproj";
    nugetDeps = [ ];
    dotnet-sdk = pkgs.dotnetCorePackages.sdk_8_0;
    dotnet-runtime = pkgs.dotnetCorePackages.aspnetcore_8_0;
    dotnetFlags = [ "-p:LidarrBin=${pkgs.lidarr}/lib/lidarr/bin" ];
    executables = [ "Probe" ];
  };
in
pkgs.testers.runNixOSTest {
  name = "lidarr-grabs";
  containers.machine = { };
  testScript = ''
    machine.start()
    machine.succeed("${probe}/bin/Probe")
  '';
}
