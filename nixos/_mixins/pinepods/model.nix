{
  config,
  outputs,
  pkgs,
  storageModel,
}:
let
  cfg = config.host.pinepods;
  aiProvider =
    if cfg == null then null else outputs.nixosConfigurations.${cfg.ollamaHost}.config or null;
  claim = storageModel.localClaims.media or null;
  ssoApplication = config.host.sso.applications.pinepods or null;
  bootstrapOwnerName = if ssoApplication == null then null else ssoApplication.bootstrapOwner;
  bootstrapOwner =
    if bootstrapOwnerName == null then null else config.host.sso.users.${bootstrapOwnerName} or null;
  containerImage = import ../../_lib/oci-image.nix {
    image = import ./image-pin.nix;
    inherit pkgs;
  };
in
{
  inherit
    aiProvider
    bootstrapOwner
    bootstrapOwnerName
    cfg
    claim
    ssoApplication
    ;
  package = pkgs.callPackage ./package { };
  apiKeyFile = "/run/pinepods-reconcile/api-key";
  user = "pinepods";
  databaseName = "pinepods";
  port = 8040;
  cachePort = 6382;
  ollamaTunnelPort = 11436;
  containerSubnet = "10.89.42.0/28";
  serviceAddress = "10.89.42.16";
  downloadsDir = if claim == null then null else "${claim.mountPoint}/podcasts/pinepods";
  storageGroup =
    if claim == null || claim.resolvedResource.directoryDefaults.group == "root" then
      null
    else
      claim.resolvedResource.directoryDefaults.group;
  service = config.host.web.services.pinepods;
  oidcClient = config.host.sso.oidc.clients.pinepods or null;
  oidcScopes = config.host.sso.oidc.baseScopes;
  image = containerImage.ref;
  inherit (containerImage) imageFile;
  bootstrapReady =
    bootstrapOwner != null
    && bootstrapOwner.mailAddressSopsKey != null
    && ssoApplication.roles ? admin
    && ssoApplication.roles ? user;
}
