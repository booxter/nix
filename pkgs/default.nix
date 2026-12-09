# You can build them using 'nix build .#example'
pkgs:
let
  appPackages = import ../apps/packages.nix { inherit pkgs; };
  atomicFileWrites = pkgs.python3Packages.callPackage ./atomic-file-writes {
    inherit (pkgs) pythonRuffCheckHook;
  };
  gitCommandRunner = pkgs.python3Packages.callPackage ./git-command-runner {
    inherit (pkgs) pythonRuffCheckHook;
  };
  mediaRepairContracts = pkgs.callPackage ./media-repair/contracts.nix { };
  mediaRepairGoModels = pkgs.callPackage ./media-repair/go-models.nix {
    contracts = mediaRepairContracts;
  };
  mediaRepairPydanticModels = pkgs.callPackage ./media-repair/pydantic-models.nix {
    contracts = mediaRepairContracts;
  };
  mediaRepair = pkgs.callPackage ./media-repair {
    goModels = mediaRepairGoModels;
    mkvtoolnixCli = pkgs.mkvtoolnix-cli;
  };
in
{
  aiosqlitepool = pkgs.callPackage ./aiosqlitepool { };

  oomd = pkgs.callPackage ./oomd { };

  opentelemetry-dotnet-instrumentation = pkgs.callPackage ./opentelemetry-dotnet-instrumentation { };

  memory-reclaim-metrics = pkgs.callPackage ./memory-reclaim-metrics {
    inherit atomicFileWrites;
    inherit (pkgs) pythonRuffCheckHook;
  };

  atomic-file-writes = atomicFileWrites;

  auth-request = pkgs.callPackage ./auth-request { };

  ssh-device = pkgs.callPackage ./ssh-device { };
  ssh-ticket = pkgs.callPackage ./ssh-ticket { inherit atomicFileWrites; };
  ssh-ticket-yubikey = pkgs.ssh-ticket.override { openssh = pkgs.openssh-yubikey; };

  codex-mcp-login = pkgs.callPackage ./codex-mcp-login { };

  codex-launcher = pkgs.callPackage ./codex-launcher { };

  firefox-devtools-mcp = pkgs.callPackage ./firefox-devtools-mcp { };

  firefox-migrate-app-data = pkgs.callPackage ./firefox-migrate-app-data { };

  get-ff-cookie = appPackages.get-ff-cookie;

  flake-input-update-summary = pkgs.callPackage ./flake-input-update-summary { };

  git-command-runner = gitCommandRunner;

  houndarr = pkgs.callPackage ./houndarr { };

  letterboxd-sync = pkgs.callPackage ./letterboxd-sync { inherit atomicFileWrites; };

  media-repair-contracts = mediaRepairContracts;

  media-repair-go-models = mediaRepairGoModels;

  media-repair-planner = pkgs.callPackage ./media-repair-planner {
    contracts = mediaRepairContracts;
    pydanticModels = mediaRepairPydanticModels;
  };

  media-repair-helper = mediaRepair.helper;

  repairr = mediaRepair.daemon;

  nix-builder-metrics = pkgs.callPackage ./nix-builder-metrics {
    inherit atomicFileWrites;
  };

  postgresql-role-password = pkgs.callPackage ./postgresql-role-password { };

  pass-idle = pkgs.callPackage ./pass-idle { };

  proxmox-bootstrap = pkgs.callPackage ./proxmox-bootstrap {
    inherit atomicFileWrites;
  };

  pythonRuffCheckHook = pkgs.callPackage ./python-ruff-check-hook { };

  storage-observability = pkgs.callPackage ./storage-observability {
    inherit atomicFileWrites;
  };
}
