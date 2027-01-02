{
  config,
  inputs,
  lib,
  osConfig,
}:
let
  workstationContext = builtins.readFile ./context.md + ''

    Use remote builders for other platforms. Use configured Nix builders as
    usual, including their automatic build-cache uploads.
  '';
in
{
  inherit workstationContext;
  context = models: workstationContext + import ./orchestration.nix models;

  environment = {
    inherit (config.home.sessionVariables) SSH_ASKPASS;
    # Agent terminals must send SSH approval prompts to the graphical helper.
    SSH_ASKPASS_REQUIRE = "force";
  };

  skills = {
    socratic-tutor = "${inputs.janestreet-agent-skills}/socratic-tutor";
  }
  // lib.optionalAttrs (osConfig.host.realm == "work") {
    weekly-report = ./skills/weekly-report;
  };
}
