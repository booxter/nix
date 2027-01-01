{
  inputs,
  pkgs,
}:
let
  evaluate =
    modules:
    inputs.nixpkgs.lib.nixosSystem {
      system = pkgs.stdenv.hostPlatform.system;
      specialArgs = { inherit inputs; };
      modules = [
        (
          { ... }:
          {
            boot.isContainer = true;
            system.stateVersion = "26.11";
            systemd.services.example = {
              script = "echo hello";
              restartIfChanged = false;
              serviceConfig.Type = "oneshot";
              wantedBy = [ "multi-user.target" ];
              aliases = [ "example-alias.service" ];
            };
            systemd.timers.example = {
              wantedBy = [ "timers.target" ];
              timerConfig.OnCalendar = "Sun 07:20";
            };
            systemd.user.services.example = {
              script = "echo hello";
              serviceConfig.Type = "oneshot";
            };
            systemd.units."ordered.service".text = ''
              [Service]
              Environment=FIRST=one
              ExecStart=/bin/true
              Environment=
              Environment=SECOND=two
            '';
            systemd.units."unsupported.service".text = ''
              [Service]
              ExecStart=/bin/true
              ProtectHoem=yes
            '';
          }
        )
      ]
      ++ modules;
    };
  initrdCandidate = evaluate [
    ../../nixos/_mixins/systemd-nix
    {
      boot.isContainer = pkgs.lib.mkForce false;
      boot.initrd.enable = true;
    }
  ];
  initrdReport = builtins.fromJSON initrdCandidate.config.system.build.systemdNixReport.text;
  native = evaluate [ ];
  candidate = evaluate [ ../../nixos/_mixins/systemd-nix ];
  report = builtins.fromJSON candidate.config.system.build.systemdNixReport.text;
  units = host: host.config.environment.etc."systemd/system".source;
  userUnits = host: host.config.environment.etc."systemd/user".source;
in
assert report.system."example.service".rendered;
assert report.system."ordered.service".rendered;
assert initrdReport.initrd != { };
assert pkgs.lib.any (unit: unit.rendered) (builtins.attrValues initrdReport.initrd);
assert report.system."example.timer".rendered;
assert report.user."example.service".rendered;
assert !report.system."unsupported.service".rendered;
assert report.system."unsupported.service".reason == "validation-errors";
assert (units candidate).drvPath != (units native).drvPath;
pkgs.runCommand "systemd-nix-bridge" { } ''
  units=${units candidate}
  native=${units native}
  grep -q '^X-RestartIfChanged=false$' "$units/example.service"
  grep -q '^OnCalendar=Sun 07:20$' "$units/example.timer"
  test "$(readlink "$units/example-alias.service")" = example.service
  test "$(readlink "$units/multi-user.target.wants/example.service")" = ../example.service
  test "$(readlink "$units/timers.target.wants/example.timer")" = ../example.timer
  diff "$native/unsupported.service" "$units/unsupported.service"
  diff "$native/ordered.service" "$units/ordered.service"
  grep -q '^ExecStart=' "${userUnits candidate}/example.service"
  touch "$out"
''
