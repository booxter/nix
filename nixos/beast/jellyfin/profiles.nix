{ lib }:
let
  movieType =
    {
      audience,
      metadataPolicy,
      ...
    }:
    let
      adult = audience == "adult";
    in
    {
      Type = "Movie";
      MetadataFetchers =
        lib.optionals adult [
          "ThePornDB Movies"
          "ThePornDB Scenes"
          "ThePornDB JAV"
        ]
        ++ [
          "TheMovieDb"
          "The Open Movie Database"
        ];
      ImageFetchers = lib.optionals adult [ "ThePornDB" ] ++ [
        "TheMovieDb"
        "The Open Movie Database"
        "Embedded Image Extractor"
        "Screen Grabber"
      ];
    }
    // lib.optionalAttrs (metadataPolicy == "tmdb-first") {
      MetadataFetcherOrder = [
        "TheMovieDb"
      ]
      ++ lib.optionals adult [
        "ThePornDB Movies"
        "ThePornDB Scenes"
        "ThePornDB JAV"
      ]
      ++ [ "The Open Movie Database" ];
      ImageFetcherOrder = [
        "TheMovieDb"
      ]
      ++ lib.optionals adult [ "ThePornDB" ]
      ++ [
        "The Open Movie Database"
        "Embedded Image Extractor"
        "Screen Grabber"
      ];
    };
in
{
  kinds = {
    movies = {
      collectionType = "movies";
      requiredPlugins = [
        "letterboxd"
        "omdb"
        "studio-images"
        "tmdb"
      ];
    };
    series = {
      collectionType = "tvshows";
      requiredPlugins = [
        "omdb"
        "studio-images"
        "tvdb"
        "tmdb"
      ];
    };
    music = {
      collectionType = "music";
      requiredPlugins = [
        "audiodb"
        "lrclib"
        "musicbrainz"
      ];
    };
  };

  audiences = {
    general.requiredPlugins = [ ];
    adult.requiredPlugins = [ "porndb" ];
  };

  typeOptions = library: [
    (movieType library)
    {
      Type = "Series";
      MetadataFetchers = [
        "Missing Episode Fetcher"
        "TheTVDB"
        "TheMovieDb"
        "The Open Movie Database"
      ];
      ImageFetchers = [
        "TheTVDB"
        "TheMovieDb"
      ];
    }
    {
      Type = "Season";
      MetadataFetchers = [
        "TheTVDB"
        "TheMovieDb"
      ];
      ImageFetchers = [
        "TheTVDB"
        "TheMovieDb"
      ];
    }
    {
      Type = "Episode";
      MetadataFetchers = [
        "TheTVDB"
        "TheMovieDb"
        "The Open Movie Database"
      ];
      ImageFetchers = [
        "TheTVDB"
        "TheMovieDb"
        "The Open Movie Database"
        "Embedded Image Extractor"
        "Screen Grabber"
      ];
    }
    {
      Type = "MusicArtist";
      MetadataFetchers = [ "MusicBrainz" ];
      ImageFetchers = [ "TheAudioDB" ];
    }
    {
      Type = "MusicAlbum";
      MetadataFetchers = [ "MusicBrainz" ];
      ImageFetchers = [ "TheAudioDB" ];
    }
    {
      Type = "Audio";
      MetadataFetchers = [ ];
      ImageFetchers = [ "Image Extractor" ];
    }
    {
      Type = "MusicVideo";
      MetadataFetchers = [ ];
      ImageFetchers = [
        "Embedded Image Extractor"
        "Screen Grabber"
      ];
    }
  ];
}
