{
  lib,
  oidc,
  libraries,
  readers,
  passwordFile,
  email,
}:
{
  enable = true;
  provision.administrator = "root";
  resources = {
    users =
      lib.genAttrs readers (_: {
        providedByOpenID = true;
      })
      // {
        root = { inherit passwordFile; };
      };
    libraries = lib.mapAttrs' (
      _: library:
      lib.nameValuePair library.displayName {
        folders = [ { fullPath = library.media.path; } ];
        mediaType = "book";
        icon = "database";
        provider = "google";
        settings.audiobooksOnly = library.media.contentType == "audiobooks";
      }
    ) libraries;
  };

  settings.authentication = {
    authActiveAuthMethods = [
      "local"
      "openid"
    ];
    authOpenIDIssuerURL = oidc.issuerUrl;
    authOpenIDAuthorizationURL = oidc.authorizationUrl;
    authOpenIDTokenURL = oidc.tokenUrl;
    authOpenIDUserInfoURL = oidc.userinfoUrl;
    authOpenIDJwksURL = oidc.jwksUrl;
    authOpenIDLogoutURL = null;
    authOpenIDClientID = oidc.clientId;
    authOpenIDClientSecretFile = oidc.secret.path;
    authOpenIDTokenSigningAlgorithm = "ES256";
    authOpenIDButtonText = "SSO";
    # Local login remains available at /login?autoLaunch=0 for rollback.
    authOpenIDAutoLaunch = true;
    authOpenIDAutoRegister = true;
    authOpenIDMatchExistingBy = "username";
    authOpenIDMobileRedirectURIs = [ "audiobookshelf://oauth" ];
    authOpenIDGroupClaim = "abs_groups";
    authOpenIDAdvancedPermsClaim = "";
    authOpenIDSubfolderForRedirectURLs = "";
  };

  settings.email.passFile = email.pass;
  settingsFiles.email = {
    inherit (email) user fromAddress;
    ereaderDevices = {
      path = email.ereaderDevices;
      format = "json";
    };
  };
}
