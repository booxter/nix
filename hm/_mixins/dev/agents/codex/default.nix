{
  config,
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  cfg = config.host.hm.dev.codex;
  inherit (osConfig.nixpkgs.hostPlatform) isDarwin;
  mcps = import ./mcp.nix {
    inherit
      config
      lib
      osConfig
      ;
  };
  shared = import ../shared.nix {
    inherit
      config
      inputs
      lib
      osConfig
      ;
  };
  profilesByRealm = {
    home = {
      models.default = "gpt-6.3-astra";
      models.implementer = "gpt-6.1-sol";
      models.specialist = "gpt-6.3-astra";
      leadEffort = "medium";
      subagentEffort = "medium";
    };
    work = {
      models.default = "gpt-6.3-astra";
      models.implementer = "gpt-6.1-sol";
      models.specialist = "gpt-6.3-astra";
      leadEffort = "medium";
      subagentEffort = "medium";
    };
  };
  inherit (profilesByRealm.${osConfig.host.realm}) models leadEffort subagentEffort;
  codexContext = shared.context models + mcps.instructions;
  # Follow the configured Codex version and preserve its voice prompt. Overrides
  # bypass Codex's first-name substitution, so render that placeholder here.
  voicePrompt =
    let
      template = builtins.readFile "${config.programs.codex.package.src}/codex-rs/prompts/templates/realtime/backend_prompt.md";
      placeholder = "{{ user_first_name }}";
      # The system prompt applies to everyone on the machine.
      rendered =
        if builtins.length (builtins.attrNames osConfig.home-manager.users) > 1 then
          lib.concatStringsSep "\n" (
            lib.filter (line: !lib.hasInfix placeholder line) (lib.splitString "\n" template)
          )
        else
          lib.replaceStrings [ placeholder ] [ (builtins.head (lib.splitString " " config.host.hm.fullName)) ]
            template;
    in
    # Codex sends overrides verbatim. Fail on new or renamed upstream placeholders
    # so upgrades cannot silently send unresolved template variables to the model.
    assert lib.assertMsg (
      !(lib.hasInfix "{{" rendered || lib.hasInfix "}}" rendered)
    ) "Codex voice prompt contains unhandled template placeholders; update its substitutions.";
    rendered;
  oauthServerNames = builtins.attrNames (
    lib.filterAttrs (_: server: server.oauth != null) config.host.hm.dev.agents.mcp.httpServers
  );
  codexMcpLogin = pkgs.codex-mcp-login.override {
    codex = config.programs.codex.package;
    serverNames = oauthServerNames;
  };
in
{
  config = {
    home.packages =
      lib.optionals (config.host.hm.env.roles.developer && cfg.enable && oauthServerNames != [ ]) [
        codexMcpLogin
      ]
      ++ lib.optional (
        config.host.hm.env.roles.developer
        && cfg.enable
        && osConfig.host.desktop != null
        && lib.meta.availableOn pkgs.stdenv.hostPlatform pkgs.chatgpt
      ) pkgs.chatgpt;

    home.file = lib.mkIf (config.host.hm.env.roles.developer && cfg.enable) (
      lib.mapAttrs' (
        name: source: lib.nameValuePair ".agents/skills/${name}" { inherit source; }
      ) shared.skills
    );

    host.hm.sketchybar.codex.enable = lib.mkDefault (
      isDarwin && cfg.enable && config.host.hm.sketchybar.enable
    );

    programs.codex = lib.mkIf (config.host.hm.env.roles.developer && cfg.enable) {
      enable = true;
      context = codexContext;
      package = pkgs.symlinkJoin {
        name = "codex-preferred-model-${pkgs.codex.version}";
        paths = [ pkgs.codex ];
        nativeBuildInputs = [ pkgs.makeWrapper ];
        postBuild = ''
          rm "$out/bin/codex"
          makeWrapper ${lib.getExe pkgs.codex-launcher} "$out/bin/codex" \
            --add-flags ${
              lib.escapeShellArg (
                lib.escapeShellArgs [
                  (lib.getExe pkgs.codex)
                  models.default
                  leadEffort
                ]
              )
            }
        '';
        # The voice prompt follows the unwrapped Codex source.
        passthru = { inherit (pkgs.codex) src; };
        meta.mainProgram = "codex";
      };

      settings = {
        model = models.default;
        model_reasoning_effort = leadEffort;
        agents = {
          enabled = true;
          default_subagent_model = models.default;
          default_subagent_reasoning_effort = subagentEffort;
          max_concurrent_threads_per_session = 2;
          # V2 ignores max_depth; the shared prompt also prohibits nesting.
          max_depth = 1;
        };
        personality = "pragmatic";
        experimental_realtime_ws_backend_prompt = voicePrompt + ''

          Speak at a noticeably faster pace, with shorter pauses, while remaining clear.
          Maintain this pace throughout the conversation.
        '';
        approvals_reviewer = "auto_review";
        desktop.keepRemoteControlAwakeWhilePluggedIn = true;
        features.prevent_idle_sleep = true;
        mcp_servers = mcps.settings;
        mcp_oauth_credentials_store = "file";
        notice.fast_default_opt_out = true;

        tui.theme = "gruvbox-dark";
        # Avoid accidental bare-Esc interrupts until Codex has safer interrupt UX:
        # https://github.com/openai/codex/issues/12582
        # https://github.com/openai/codex/issues/14509
        tui.keymap.chat.interrupt_turn = "f12";
        tui.vim_mode_default = true;
        tui.status_line = [
          "model-with-reasoning"
          "current-dir"
          "context-remaining"
          "total-input-tokens"
          "total-output-tokens"
        ];
        shell_environment_policy.set = shared.environment;
      };
    };
  };
}
