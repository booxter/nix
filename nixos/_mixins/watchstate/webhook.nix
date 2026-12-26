{
  lib,
  pkgs,
  watchstateModel,
  ...
}:
let
  inherit (watchstateModel) cfg localUrl;
in
{
  config = lib.mkIf (cfg != null) {
    services.jellyfin.apinix.resources.plugins."71552a5a5c5c4350a2aeebe451a30173" = {
      name = "Webhook";
      configurationFile = toString (
        (pkgs.formats.json { }).generate "webhook.json" {
          GenericOptions = [
            {
              WebhookName = "WatchState Global Webhook";
              WebhookUri = "${localUrl}/v1/api/webhook";
              NotificationTypes = [
                "ItemAdded"
                "UserDataSaved"
                "PlaybackStart"
                "PlaybackStop"
              ];
              UserFilter = [ ];
              EnableMovies = true;
              EnableEpisodes = true;
              EnableSeries = false;
              EnableSeasons = false;
              EnableAlbums = false;
              EnableSongs = false;
              EnableVideos = false;
              SendAllProperties = true;
              TrimWhitespace = true;
              SkipEmptyMessageBody = true;
              EnableWebhook = true;
              Headers = [
                {
                  Key = "Content-Type";
                  Value = "application/json";
                }
              ];
              Fields = [ ];
            }
          ];
        }
      );
    };
  };
}
