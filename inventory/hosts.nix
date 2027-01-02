{
  fleetHosts,
  lib,
  ssh,
}:
let
  readPublicKey = import ../common/_lib/read-public-key.nix { inherit lib; };
  workHosts = [
    "JGWXHWDL4X"
    "nv"
    "nvws"
  ];
  untrustedHosts = [ "zoltar" ];
  prometheusEndpointInventory.beast.jellyfin = {
    port = 9594;
    path = "/metrics";
  };
  defaultTicketPolicy = {
    allowX11Forwarding = false;
    defaultTtl = "30m";
    maxTtl = "2h";
  };
  ticketPolicyOverrides.frame.allowX11Forwarding = true;
  userEnvironmentTierOverrides = {
    frame = "workstation";
    nv = "developer";
  };
  vncInventory = {
    frame = {
      connection = "ssh-tunnel";
      displays = [
        {
          name = "left";
          port = 5933;
          primary = true;
        }
        {
          name = "right";
          port = 5934;
          primary = false;
        }
      ];
    };
    mair = {
      connection = "direct";
      displays = [ ];
    };
    mmini = {
      connection = "direct";
      displays = [ ];
    };
  };
  knownHostNamesFor =
    platform: name:
    let
      lowercaseName = lib.toLower name;
    in
    lib.unique (
      [ name ]
      ++ lib.optional (lowercaseName != name) lowercaseName
      ++ lib.optional (platform == "nixos") "${name}.home.arpa"
      ++ [ "${name}.local" ]
      ++ lib.optional (lowercaseName != name) "${lowercaseName}.local"
    );
  hostFor = platform: system: name: path: {
    inherit platform system;
    trusted = !builtins.elem name untrustedHosts;
    observability.prometheusEndpoints = prometheusEndpointInventory.${name} or { };
    realm = if builtins.elem name workHosts then "work" else "home";
    site = "home";
    userEnvironmentTier =
      userEnvironmentTierOverrides.${name} or (if platform == "darwin" then "workstation" else "base");
    remoteControl.vnc = vncInventory.${name} or null;
    ssh = {
      knownHostNames = knownHostNamesFor platform name;
      operatorAuthorizedKeys = ssh.operators.${name} or [ ];
      publicHostKey = readPublicKey (path + "/ssh_host_ed25519_key.pub");
      ticketIssuerPublicKey = ssh.ticketIssuers.${name} or null;
      ticketPolicy = defaultTicketPolicy // (ticketPolicyOverrides.${name} or { });
    };
  };
in
lib.mapAttrs (hostFor "nixos" "x86_64-linux") fleetHosts.nixos
// lib.mapAttrs (hostFor "darwin" "aarch64-darwin") fleetHosts.darwin
