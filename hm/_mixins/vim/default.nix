{
  config,
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
{
  imports = [
    inputs.nixvim.homeModules.nixvim
  ];

  options.host.hm.vim.package = lib.mkOption {
    type = lib.types.package;
    readOnly = true;
    description = "Configured Vim package shared by Home Manager consumers.";
  };

  config = {
    host.hm.vim.package = config.programs.nixvim.build.package;

    programs.nixvim = {
      enable = true;
      defaultEditor = true;
      viAlias = true;
      vimAlias = true;
      vimdiffAlias = true;
      nixpkgs.useGlobalPackages = true;

      extraFiles."after/queries/nix/injections.scm".source = ./nix-injections.scm;
      extraFiles."after/ftplugin/go.vim".text = ''
        setlocal tabstop=4
        let b:undo_ftplugin .= ' | setlocal tabstop<'
      '';

      env = lib.optionalAttrs osConfig.nixpkgs.hostPlatform.isDarwin {
        LLDB_DEBUGSERVER_PATH = "/Library/Developer/CommandLineTools/Library/PrivateFrameworks/LLDB.framework/Versions/A/Resources/debugserver";
      };

      # copy to system clipboard
      clipboard.register = "unnamedplus";

      # some dependencies
      extraPackages = with pkgs; [
        ansible
        ansible-lint
        golangci-lint
        nixfmt
        ripgrep
        vscode-extensions.vadimcn.vscode-lldb.adapter
      ];

      diagnostic.settings = {
        virtual_lines = false;
        virtual_text = true;
      };

      plugins = {
        conform-nvim = {
          enable = true;
          settings = {
            formatters_by_ft.nix = [ "nixfmt" ];
            format_on_save = {
              timeout_ms = 2000;
              lsp_format = "never";
            };
          };
        };

        lualine.enable = true;
        lsp = {
          enable = true;
          servers = {
            # disable until shellcheck no longer ooms:
            # https://github.com/koalaman/shellcheck/issues/2721
            # bashls.enable = true;
            dockerls.enable = true;
            golangci_lint_ls.enable = true;
            gopls.enable = true;
            html.enable = true;
            jsonls.enable = true;
            lua_ls.enable = true;
            marksman.enable = true; # markdown
            nixd = {
              enable = true; # nix
              settings.formatting.command = [ "nixfmt" ];
            };
            perlpls.enable = true; # perl
            pyright.enable = true; # python
            rust_analyzer = {
              enable = true;
              # Project development shells provide the Rust toolchain.
              installCargo = false;
              installRustc = false;
              installRustfmt = false;
            };
            sqls.enable = true; # SQL
            taplo.enable = true; # toml
            yamlls.enable = true; # toml

            clangd.enable = true;
            clangd.extraOptions.capabilities.offsetEncoding = "utf-16";
          };
        };
        lsp-lines.enable = true;

        cmp = {
          enable = true;
          autoEnableSources = true;
        };
        cmp-async-path.enable = true;
        cmp-buffer.enable = true;
        cmp-cmdline.enable = true;
        cmp-cmdline-history.enable = true;
        cmp-conventionalcommits.enable = true;
        cmp-git.enable = true;
        cmp-nvim-lsp.enable = true;
        cmp-nvim-lsp-signature-help.enable = true;
        cmp-tmux.enable = true;
        cmp-treesitter.enable = true;
        cmp-zsh.enable = true;

        copilot-vim = {
          enable = true;
          settings.workspace_folders = [ "~/src" ];
        };

        # debugger
        dap.enable = true;
        dap-go = {
          enable = true;
          # fix remote debugger attach for devspace
          package = pkgs.vimPlugins.nvim-dap-go.overrideAttrs (old: {
            patches = (old.patches or [ ]) ++ [
              (pkgs.fetchpatch {
                url = "https://github.com/leoluz/nvim-dap-go/pull/106/commits/37d5ac0185b8e0671bc8614ac41a71d38a96b2bc.patch";
                hash = "sha256-Mhn+gQPibiB7ZmEA4GHwqvcHfU4SVDMzvfleZPIZvIM=";
              })
            ];
          });
        };
        dap-lldb.enable = true;
        dap-python.enable = true;
        dap-ui.enable = true;
        dap-virtual-text.enable = true;

        fugitive.enable = true;
        gitsigns.enable = true;

        telescope = {
          enable = true;
          extensions = {
            file-browser.enable = true;
            undo.enable = true;
          };
        };

        tmux-navigator.enable = true;
        treesitter = {
          enable = true;
          highlight.enable = true;
        };
        toggleterm.enable = true;
        web-devicons.enable = true;
      };

      extraPlugins = with pkgs.vimPlugins; [
        nerdtree
        vim-polyglot
        vimux
      ];

      keymaps = [
        {
          key = "<Leader>l";
          action = "<CMD>lua require('lsp_lines').toggle()<CR><CMD>set diagnostic.settings.virtual_text!<CR>";
        }
        {
          key = "<Leader>dc";
          action = "<CMD>lua require'dap'.continue()<CR>";
        }
        {
          key = "<Leader>dn";
          action = "<CMD>lua require'dap'.step_over()<CR>";
        }
        {
          key = "<Leader>di";
          action = "<CMD>lua require'dap'.step_into()<CR>";
        }
        {
          key = "<Leader>do";
          action = "<CMD>lua require'dap'.step_out()<CR>";
        }
        {
          key = "<Leader>du";
          action = "<CMD>lua require'dap'.up()<CR>";
        }
        {
          key = "<Leader>dd";
          action = "<CMD>lua require'dap'.down()<CR>";
        }
        {
          key = "<Leader>b";
          action = "<CMD>lua require'dap'.toggle_breakpoint()<CR>";
        }
        {
          key = "<Leader>B";
          action = "<CMD>lua require'dap'.set_breakpoint(vim.fn.input('Breakpoint condition: '))<CR>";
        }
        {
          key = "<Leader>lp";
          action = "<CMD>lua require'dap'.set_breakpoint(nil, nil, vim.fn.input('Log point message: '))<CR>";
        }
        {
          key = "<Leader>dr";
          action = "<CMD>lua require'dap'.repl.open()<CR>";
        }
        {
          key = "<Leader>dl";
          action = "<CMD>lua require'dap'.run_last()<CR>";
        }
      ];

      extraConfigVim = ''
        " Show relative except for current line
        set number
        set relativenumber

        " Vimux runner mappings
        " \vp for command prompt
        map <Leader>vp :VimuxPromptCommand<CR>
        " \vl to run latest command
        map <Leader>vl :VimuxRunLastCommand<CR>
      '';

      extraConfigLua = ''
        -- Automatically open DAP UI on debugger activated
        local dap, dapui = require("dap"), require("dapui")
        dap.listeners.before.attach.dapui_config = function()
          dapui.open()
        end
        dap.listeners.before.launch.dapui_config = function()
          dapui.open()
        end
        dap.listeners.before.event_terminated.dapui_config = function()
          dapui.close()
        end
        dap.listeners.before.event_exited.dapui_config = function()
          dapui.close()
        end
      '';
    };
  };
}
